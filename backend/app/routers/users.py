from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth.telegram import get_current_user, require_active_user, require_admin
from app.database import get_db
from app.models.fiscal_debt import FiscalDebt
from app.models.user import User
from app.money import to_cents
from app.schemas.user import AdminUserOut, DeletionPreviewOut, MeOut, UserBulkCreate, UserCreate, UserOut
from app.services.audit import diff, record, snapshot
from app.services.members import delete_member, deleted_label, deletion_preview, has_history
from app.services.messaging import send_event_message

router = APIRouter()

# Fiscal debts that are still owed.
OPEN_DEBT_STATUSES = ("unpaid", "payment_pending")


def _get_user(db: Session, user_id: int, *, lock: bool = False) -> User:
    """A user the admin can act on; deleted (anonymized) members count as gone."""
    query = db.query(User).filter(User.id == user_id, User.deleted_at.is_(None))
    if lock:
        query = query.with_for_update()
    user = query.first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.get("/me", response_model=MeOut)
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    debt_total = (
        db.query(func.coalesce(func.sum(FiscalDebt.amount), 0))
        .filter(
            FiscalDebt.user_id == user.id,
            FiscalDebt.status.in_(OPEN_DEBT_STATUSES),
        )
        .scalar()
    )
    debt_total = to_cents(debt_total or 0)
    return MeOut(
        id=user.id,
        telegram_id=user.telegram_id,
        first_name=user.first_name,
        last_name=user.last_name,
        username=user.username,
        is_admin=user.is_admin,
        is_active=user.is_active,
        balance=user.balance,
        approved_at=user.approved_at,
        created_at=user.created_at,
        fiscal_debt_total=debt_total,
        total_balance=user.balance,
    )


@router.get("/users", response_model=list[AdminUserOut])
def list_users(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    open_debts = dict(
        db.query(FiscalDebt.user_id, func.sum(FiscalDebt.amount))
        .filter(FiscalDebt.status.in_(OPEN_DEBT_STATUSES))
        .group_by(FiscalDebt.user_id)
        .all()
    )
    return [
        AdminUserOut.model_validate(user).model_copy(update={"fiscal_debt_total": to_cents(open_debts.get(user.id, 0))})
        for user in db.query(User).filter(User.deleted_at.is_(None)).order_by(User.first_name).all()
    ]


@router.get("/leaderboard", response_model=list[UserOut])
def leaderboard(
    _user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(User)
        .filter(User.is_active == True)  # noqa: E712
        .order_by(User.balance.asc())
        .all()
    )


@router.post("/users", response_model=UserOut)
def create_user(
    data: UserCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    existing = db.query(User).filter(User.telegram_id == data.telegram_id).first()
    if existing:
        raise HTTPException(status_code=409, detail="User with this telegram_id already exists")

    user = User(
        telegram_id=data.telegram_id,
        first_name=data.first_name,
        last_name=data.last_name,
        username=data.username,
        added_by_id=admin.id,
    )
    db.add(user)
    db.flush()
    record(
        db,
        admin,
        "user.create",
        user,
        label=user.first_name,
        changes=diff({}, snapshot(user, "telegram_id", "first_name", "last_name", "username")),
    )
    db.commit()
    db.refresh(user)
    return user


@router.post("/users/bulk", response_model=list[UserOut])
def bulk_create_users(
    data: UserBulkCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    created = []
    for u in data.users:
        existing = db.query(User).filter(User.telegram_id == u.telegram_id).first()
        if existing:
            continue
        user = User(
            telegram_id=u.telegram_id,
            first_name=u.first_name,
            last_name=u.last_name,
            username=u.username,
            added_by_id=admin.id,
        )
        db.add(user)
        created.append(user)
    if created:
        record(
            db,
            admin,
            "user.bulk_create",
            note=f"Added {len(created)} members: " + ", ".join(u.first_name for u in created),
        )
    db.commit()
    for u in created:
        db.refresh(u)
    return created


@router.put("/users/deactivate-all")
def deactivate_all_non_admin_users(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Deactivate every active non-admin member, exactly like the single action.

    Balances are kept (they stay owed, and become debts when a period closes).
    No Telegram messages are sent, so nobody is messaged en masse.
    """
    users = db.query(User).filter(User.is_admin == False, User.is_active == True).all()  # noqa: E712
    for user in users:
        user.is_active = False
    record(db, admin, "user.deactivate_all", note=f"Deactivated {len(users)} non-admin members")
    db.commit()
    return {"deactivated": len(users)}


@router.put("/users/{user_id}/activate", response_model=UserOut)
def activate_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_user(db, user_id)
    record(
        db,
        admin,
        "user.activate",
        user,
        label=user.first_name,
        changes={"is_active": {"from": user.is_active, "to": True}},
    )
    user.is_active = True
    db.commit()
    db.refresh(user)

    send_event_message(db, "user_approved", user, {"user": user.first_name})

    return user


@router.put("/users/{user_id}/deactivate", response_model=UserOut)
def deactivate_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_user(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot deactivate yourself")
    record(
        db,
        admin,
        "user.deactivate",
        user,
        label=user.first_name,
        changes={"is_active": {"from": user.is_active, "to": False}},
    )
    user.is_active = False
    db.commit()
    db.refresh(user)

    send_event_message(db, "user_deactivated", user, {"user": user.first_name})

    return user


@router.put("/users/{user_id}/promote", response_model=UserOut)
def promote_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_user(db, user_id)
    record(
        db,
        admin,
        "user.promote",
        user,
        label=user.first_name,
        changes={"is_admin": {"from": user.is_admin, "to": True}},
    )
    user.is_admin = True
    db.commit()
    db.refresh(user)

    send_event_message(db, "user_promoted", user, {"user": user.first_name})

    return user


@router.put("/users/{user_id}/demote", response_model=UserOut)
def demote_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_user(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot demote yourself")
    # Ensure at least one admin remains
    admin_count = db.query(User).filter(User.is_admin == True, User.is_active == True).count()  # noqa: E712
    if admin_count <= 1:
        raise HTTPException(status_code=400, detail="Cannot demote the last admin")
    record(
        db,
        admin,
        "user.demote",
        user,
        label=user.first_name,
        changes={"is_admin": {"from": user.is_admin, "to": False}},
    )
    user.is_admin = False
    db.commit()
    db.refresh(user)

    send_event_message(db, "user_demoted", user, {"user": user.first_name})

    return user


@router.delete("/users/{user_id}/deny")
def deny_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_user(db, user_id)
    if user.is_active:
        raise HTTPException(status_code=400, detail="Cannot deny an active user")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot deny yourself")
    # Deny hard-deletes the row, which only works for a registration that never
    # became a member: a former member's transactions, debts etc. point at it.
    if user.approved_at is not None:
        raise HTTPException(
            status_code=409,
            detail="This member has been approved before; deactivate or delete them instead",
        )
    if has_history(db, user.id):
        raise HTTPException(
            status_code=409,
            detail="This user has history (transactions, debts, spins or rewards) and can't be removed",
        )

    user_name = user.first_name

    record(db, admin, "user.deny", user, label=user_name, note="Registration denied; the user was removed")
    # Delete the user from the database
    db.delete(user)
    db.commit()

    return {"message": f"User {user_name} has been denied and removed"}


@router.get("/users/{user_id}/deletion-preview", response_model=DeletionPreviewOut)
def get_deletion_preview(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """What deleting this member would write off, and anything that stops it."""
    return deletion_preview(db, _get_user(db, user_id), admin)


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a deactivated member by anonymizing them (see services/members.py)."""
    user = _get_user(db, user_id, lock=True)
    preview = deletion_preview(db, user, admin)
    if preview.blockers:
        raise HTTPException(status_code=409, detail="; ".join(preview.blockers))
    delete_member(db, user, admin, preview)
    db.commit()
    return {"message": f"Member deleted; their history is kept as {deleted_label(user_id)}"}
