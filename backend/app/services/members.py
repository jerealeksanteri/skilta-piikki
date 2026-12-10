"""Member lifecycle helpers shared by the user endpoints.

Deleting a member anonymizes them instead of removing the row: their
transactions, fiscal debts, spins and reward grants keep pointing at it, so
reports, fiscal periods, exports and the ledger stay correct. What is still
owed is written off (and credit forfeited) through the ledger first.
"""

import json
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.fiscal_debt import FiscalDebt
from app.models.reward_grant import RewardGrant
from app.models.slot_machine_spin import SlotMachineSpin
from app.models.transaction import Transaction
from app.models.user import User
from app.money import ZERO, to_cents
from app.services import decisions
from app.services.audit import record
from app.services.ledger import record_adjustment
from app.services.reward_schedule import utcnow


def has_history(db: Session, user_id: int) -> bool:
    """Whether any records point at this user, which a hard delete would break."""
    return db.scalar(
        select(
            or_(
                exists().where(Transaction.user_id == user_id),
                exists().where(FiscalDebt.user_id == user_id),
                exists().where(SlotMachineSpin.user_id == user_id),
                exists().where(RewardGrant.user_id == user_id),
            )
        )
    )


def deleted_label(user_id: int) -> str:
    return f"Deleted member #{user_id}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


@dataclass
class DeletionPreview:
    balance: Decimal
    fiscal_debt_to_write_off: Decimal
    blockers: list[str] = field(default_factory=list)


def deletion_preview(db: Session, user: User, admin: User) -> DeletionPreview:
    """What deleting this member would write off, and what stops it right now."""
    blockers: list[str] = []
    if user.id == admin.id:
        blockers.append("You can't delete yourself")
    if user.is_active:
        blockers.append("Deactivate the member first")
    if user.approved_at is None:
        blockers.append("This is a pending registration; use Deny instead")
    if user.is_admin:
        blockers.append("Demote the member first")

    pending = db.scalar(select(func.count()).where(Transaction.user_id == user.id, Transaction.status == "pending"))
    if pending:
        blockers.append(f"{_count(pending, 'pending transaction', 'pending transactions')}: approve or reject first")
    payments = db.scalar(
        select(func.count()).where(FiscalDebt.user_id == user.id, FiscalDebt.status == "payment_pending")
    )
    if payments:
        blockers.append(
            f"{_count(payments, 'fiscal debt payment is', 'fiscal debt payments are')} waiting for approval"
        )
    # An approval or rejection that can still be undone would move the balance
    # again after the write-off.
    undoable = db.scalar(
        select(func.count()).where(
            Transaction.user_id == user.id,
            Transaction.status.in_(("approved", "rejected")),
            Transaction.decided_until.is_not(None),
            Transaction.decided_until >= decisions.now() - decisions.GRACE,
        )
    )
    if undoable:
        blockers.append(
            f"{_count(undoable, 'decision', 'decisions')} can still be undone; finish or wait for the undo window"
        )

    unpaid = db.scalar(
        select(func.coalesce(func.sum(FiscalDebt.amount), 0)).where(
            FiscalDebt.user_id == user.id, FiscalDebt.status == "unpaid"
        )
    )
    return DeletionPreview(
        balance=to_cents(user.balance), fiscal_debt_to_write_off=to_cents(unpaid or 0), blockers=blockers
    )


# Fields of the member's own audit entries (e.g. user.create) that identify the person.
_IDENTITY_FIELDS = ("telegram_id", "first_name", "last_name", "username")
_REMOVED = "[removed]"


def _scrub_audit_log(db: Session, user: User, label: str) -> None:
    """Remove the member's identity from past audit entries; the entries themselves stay."""
    db.query(AuditLog).filter(AuditLog.actor_id == user.id).update(
        {AuditLog.actor_name: label}, synchronize_session=False
    )

    for entry in db.query(AuditLog).filter(AuditLog.target_type == "users", AuditLog.target_id == user.id):
        entry.target_label = label
        if entry.changes:
            changes = json.loads(entry.changes)
            for name in _IDENTITY_FIELDS:
                if name in changes:
                    changes[name] = {"from": _REMOVED, "to": _REMOVED}
            entry.changes = json.dumps(changes)

    # Transactions and debts are labelled "Payment 5.00 € · Name" / "Debt 5.00 € · Name", with
    # the name the member had then (it follows their Telegram profile), so the whole suffix goes.
    for model in (Transaction, FiscalDebt):
        ids = select(model.id).where(model.user_id == user.id)
        entries = db.query(AuditLog).filter(
            AuditLog.target_type == model.__tablename__,
            AuditLog.target_id.in_(ids),
            AuditLog.target_label.contains("· "),
        )
        for entry in entries:
            entry.target_label = f"{entry.target_label.rsplit('· ', 1)[0]}· {label}"


def delete_member(db: Session, user: User, admin: User, preview: DeletionPreview) -> None:
    """Write off what is open, then anonymize the member. No commit; the caller checked the blockers."""
    label = deleted_label(user.id)
    notes: list[str] = []

    if user.balance < 0:
        record_adjustment(db, user, -user.balance, "Written off on account deletion", admin.id)
        notes.append(f"{-preview.balance} € balance written off")
    elif user.balance > 0:
        record_adjustment(db, user, -user.balance, "Credit forfeited on account deletion", admin.id)
        notes.append(f"{preview.balance} € credit forfeited")

    if preview.fiscal_debt_to_write_off > ZERO:
        db.query(FiscalDebt).filter(FiscalDebt.user_id == user.id, FiscalDebt.status == "unpaid").update(
            {FiscalDebt.status: "written_off"}, synchronize_session=False
        )
        notes.append(f"{preview.fiscal_debt_to_write_off} € fiscal debts written off")

    _scrub_audit_log(db, user, label)

    user.first_name = label
    user.last_name = None
    user.username = None
    # Frees the real Telegram ID (unique, NOT NULL); never a real one.
    user.telegram_id = -user.id
    user.deleted_at = utcnow()

    record(
        db,
        admin,
        "user.delete",
        user,
        label=label,
        note="Member deleted and anonymized" + (f"; {', '.join(notes)}" if notes else ""),
    )
