import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.models.audit_log import AuditLog
from app.models.fiscal_debt import FiscalDebt
from app.models.fiscal_period import FiscalPeriod
from app.models.message_template import MessageTemplate
from app.models.transaction import Transaction
from app.models.user import User
from app.services import decisions, ledger
from app.services.fiscal_stats import period_stats
from app.services.messaging import send_bulk_event_message, send_event_message


@pytest.fixture
def admin(make_user):
    return make_user("Admin", is_admin=True)


@pytest.fixture
def period(db):
    period = FiscalPeriod(started_at=datetime(2026, 9, 1))
    db.add(period)
    db.commit()
    return period


@pytest.fixture
def no_messages(monkeypatch):
    sent = []
    monkeypatch.setattr("app.routers.users.send_event_message", lambda *a, **k: sent.append(a))
    return sent


def _former_member(db, make_user, client, name="Matti", balance="0.00"):
    """An approved member with a purchase history, then deactivated."""
    user = make_user(name)
    user.username = "matti_tg"
    user.last_name = "Meikäläinen"
    if Decimal(balance) != 0:
        db.add(Transaction(user_id=user.id, type="purchase", amount=Decimal(balance), status="approved"))
        user.balance = Decimal(balance)
    db.commit()
    assert client.put(f"/api/users/{user.id}/deactivate").status_code == 200
    db.refresh(user)
    return user


def _debt(db, user, period, amount, status):
    debt = FiscalDebt(fiscal_period_id=period.id, user_id=user.id, amount=Decimal(amount), status=status)
    db.add(debt)
    db.commit()
    return debt


def test_delete_anonymizes_and_writes_off(db, make_user, client_as, admin, period, no_messages):
    client = client_as(admin)
    member = _former_member(db, make_user, client, balance="-12.50")
    telegram_id = member.telegram_id
    unpaid = _debt(db, member, period, "30.00", "unpaid")
    paid = _debt(db, member, period, "5.00", "paid")
    db.add(
        AuditLog(
            actor_id=admin.id,
            actor_name="Admin",
            action="fiscal_debt.mark_paid",
            target_type="fiscal_debts",
            target_id=paid.id,
            target_label="Debt 5.00 € · Matti",
        )
    )
    db.add(AuditLog(actor_id=member.id, actor_name="Matti", action="something", target_type=None))
    db.commit()
    no_messages.clear()

    r = client.delete(f"/api/users/{member.id}")

    assert r.status_code == 200, r.text
    db.expire_all()
    member = db.get(User, member.id)
    label = f"Deleted member #{member.id}"
    assert (member.first_name, member.last_name, member.username) == (label, None, None)
    assert member.telegram_id == -member.id
    assert member.deleted_at is not None
    assert not member.is_active
    assert member.balance == Decimal("0.00")
    (adj,) = db.query(Transaction).filter(Transaction.type == "adjustment").all()
    assert (adj.amount, adj.note, adj.created_by_id) == (Decimal("12.50"), "Written off on account deletion", admin.id)
    assert db.get(FiscalDebt, unpaid.id).status == "written_off"
    assert db.get(FiscalDebt, paid.id).status == "paid"
    assert ledger.find_mismatches(db)[1] == []

    # The person's name is gone from the audit log; the actions are kept.
    entries = db.query(AuditLog).all()
    assert not any("Matti" in (e.actor_name or "") + (e.target_label or "") for e in entries)
    assert {e.target_label for e in entries if e.target_type == "users"} == {label}
    assert db.query(AuditLog).filter(AuditLog.target_label == f"Debt 5.00 € · {label}").count() == 1
    (deleted,) = db.query(AuditLog).filter(AuditLog.action == "user.delete").all()
    assert deleted.target_label == label
    assert "12.50 € balance written off" in deleted.note
    assert "30.00 € fiscal debts written off" in deleted.note
    assert "Matti" not in deleted.note

    assert no_messages == []
    assert member.id not in [u["id"] for u in client.get("/api/users").json()]
    # The Telegram ID is free again: the person can register anew.
    db.add(User(telegram_id=telegram_id, first_name="Matti", is_active=False))
    db.commit()


def test_delete_forfeits_credit(db, make_user, client_as, admin):
    client = client_as(admin)
    member = _former_member(db, make_user, client, balance="5.00")

    assert client.delete(f"/api/users/{member.id}").status_code == 200

    (adj,) = db.query(Transaction).filter(Transaction.type == "adjustment").all()
    assert (adj.amount, adj.note) == (Decimal("-5.00"), "Credit forfeited on account deletion")
    deleted = db.query(AuditLog).filter(AuditLog.action == "user.delete").one()
    assert "5.00 € credit forfeited" in deleted.note
    db.refresh(member)
    assert member.balance == Decimal("0.00")


def test_written_off_debts_count_separately_in_period_stats(db, make_user, client_as, admin, period):
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    other = make_user("Other")
    _debt(db, member, period, "30.00", "unpaid")
    _debt(db, other, period, "10.00", "paid")
    _debt(db, other, period, "4.00", "unpaid")

    client.delete(f"/api/users/{member.id}")
    stats = period_stats(db, period)

    assert stats.total_debt == Decimal("44.00")
    assert stats.debt_collected == Decimal("10.00")
    assert stats.debt_written_off == Decimal("30.00")
    assert stats.debt_outstanding == Decimal("4.00")


def test_deleted_member_cannot_be_reactivated(db, make_user, client_as, admin):
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    client.delete(f"/api/users/{member.id}")

    assert client.put(f"/api/users/{member.id}/activate").status_code == 404
    assert client.delete(f"/api/users/{member.id}").status_code == 404


def test_preview_lists_amounts_and_blockers(db, make_user, client_as, admin, period):
    client = client_as(admin)
    member = _former_member(db, make_user, client, balance="-2.00")
    _debt(db, member, period, "7.00", "unpaid")
    _debt(db, member, period, "3.00", "payment_pending")

    preview = client.get(f"/api/users/{member.id}/deletion-preview").json()

    assert preview["balance"] == -2.0
    assert preview["fiscal_debt_to_write_off"] == 7.0
    assert preview["blockers"] == ["1 fiscal debt payment is waiting for approval"]


def _blocked(client, user_id):
    r = client.delete(f"/api/users/{user_id}")
    assert r.status_code == 409, r.text
    return r.json()["detail"]


def test_refuses_active_pending_and_admin(db, make_user, client_as, admin):
    client = client_as(admin)
    active = make_user("Active")
    pending = make_user("Pending", is_active=False)
    old_admin = make_user("OldAdmin", is_admin=True)
    client.put(f"/api/users/{old_admin.id}/deactivate")

    assert "Deactivate" in _blocked(client, active.id)
    assert "Deny" in _blocked(client, pending.id)
    assert "Demote" in _blocked(client, old_admin.id)
    db.expire_all()
    assert db.get(User, active.id).deleted_at is None


def test_refuses_while_items_are_pending(db, make_user, client_as, admin, period):
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    db.add(Transaction(user_id=member.id, type="payment", amount=Decimal("5.00"), status="pending"))
    _debt(db, member, period, "3.00", "payment_pending")

    detail = _blocked(client, member.id)

    assert "1 pending transaction" in detail
    assert "1 fiscal debt payment" in detail


def test_refuses_while_a_decision_can_be_undone(db, make_user, client_as, admin):
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    db.add(
        Transaction(
            user_id=member.id,
            type="payment",
            amount=Decimal("5.00"),
            status="approved",
            decided_until=decisions.now() + timedelta(minutes=5),
        )
    )
    db.commit()

    assert "undo" in _blocked(client, member.id)


def test_written_off_debt_cannot_be_marked_paid(db, make_user, client_as, admin, period):
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    debt = _debt(db, member, period, "8.00", "unpaid")
    client.delete(f"/api/users/{member.id}")

    r = client.put(f"/api/fiscal-debts/{debt.id}/mark-paid")

    assert r.status_code == 400
    db.refresh(debt)
    assert debt.status == "written_off"


def test_scrub_covers_old_names_and_create_snapshot(db, make_user, client_as, admin):
    """Labels keep the name from when they were written; Telegram renames don't update them."""
    client = client_as(admin)
    r = client.post("/api/users", json={"telegram_id": 4242, "first_name": "Matti", "username": "matti_tg"})
    member = db.get(User, r.json()["id"])
    tx = Transaction(user_id=member.id, type="payment", amount=Decimal("5.00"), status="approved")
    db.add(tx)
    db.flush()
    db.add(
        AuditLog(
            actor_id=admin.id,
            actor_name="Admin",
            action="transaction.approve",
            target_type="transactions",
            target_id=tx.id,
            target_label="Payment 5.00 € · Matti V",
        )
    )
    member.first_name = "Matti Renamed"
    db.commit()
    client.put(f"/api/users/{member.id}/deactivate")

    assert client.delete(f"/api/users/{member.id}").status_code == 200

    label = f"Deleted member #{member.id}"
    entries = db.query(AuditLog).all()
    blob = " ".join(f"{e.actor_name} {e.target_label} {e.changes} {e.note}" for e in entries)
    assert "Matti" not in blob and "matti_tg" not in blob and "4242" not in blob
    assert db.query(AuditLog).filter(AuditLog.target_label == f"Payment 5.00 € · {label}").count() == 1
    created = db.query(AuditLog).filter(AuditLog.action == "user.create").one()
    changes = json.loads(created.changes)
    assert set(changes) == {"telegram_id", "first_name", "username"}
    assert all(v == {"from": "[removed]", "to": "[removed]"} for v in changes.values())


def test_no_messages_to_deleted_members(db, make_user, client_as, admin, monkeypatch):
    sent = []
    monkeypatch.setattr("app.services.messaging.send_message", lambda chat_id, text: sent.append(chat_id) or True)
    client = client_as(admin)
    member = _former_member(db, make_user, client)
    client.delete(f"/api/users/{member.id}")
    db.refresh(member)
    db.add(MessageTemplate(event_type="payment_approved", template="Hi {user}", is_active=True))
    db.commit()

    assert send_event_message(db, "payment_approved", member, {"user": member.first_name}) is False
    assert send_bulk_event_message(db, "payment_approved", [(member, {"user": member.first_name})]) == 0
    assert sent == []
