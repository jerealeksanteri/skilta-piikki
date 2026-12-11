from datetime import datetime
from decimal import Decimal

import pytest

from app.models.audit_log import AuditLog
from app.models.fiscal_debt import FiscalDebt
from app.models.fiscal_period import FiscalPeriod
from app.models.transaction import Transaction
from app.models.user import User
from app.services import ledger


def _set_balance(db, user, amount: str):
    db.add(Transaction(user_id=user.id, type="purchase", amount=Decimal(amount), status="approved"))
    user.balance = Decimal(amount)
    db.commit()


def test_deactivate_all_keeps_balances(db, make_user, client_as, monkeypatch):
    sent = []
    monkeypatch.setattr("app.routers.users.send_event_message", lambda *a, **k: sent.append(a))
    admin = make_user("Admin", is_admin=True)
    alice = make_user("Alice")
    bob = make_user("Bob")
    pending = make_user("Pending", is_active=False)
    _set_balance(db, alice, "-12.50")
    _set_balance(db, bob, "4.00")

    r = client_as(admin).put("/api/users/deactivate-all")

    assert r.status_code == 200, r.text
    assert r.json() == {"deactivated": 2}
    for user in (alice, bob, pending):
        db.refresh(user)
        assert not user.is_active
    db.refresh(admin)
    assert admin.is_active
    assert (alice.balance, bob.balance) == (Decimal("-12.50"), Decimal("4.00"))
    assert db.query(Transaction).filter(Transaction.type == "adjustment").count() == 0
    assert sent == []
    entry = db.query(AuditLog).filter(AuditLog.action == "user.deactivate_all").one()
    assert entry.note == "Deactivated 2 non-admin members"
    assert ledger.find_mismatches(db)[1] == []


def test_deactivate_all_is_admin_only(make_user, client_as):
    alice = make_user("Alice")
    assert client_as(alice).put("/api/users/deactivate-all").status_code == 403


def test_approved_at_marks_first_approval_only(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    member = make_user("Member")
    pending = make_user("Pending", is_active=False)
    assert member.approved_at is not None
    assert pending.approved_at is None

    client = client_as(admin)
    assert client.put(f"/api/users/{pending.id}/activate").json()["approved_at"] is not None
    first = member.approved_at
    client.put(f"/api/users/{member.id}/deactivate")
    client.put(f"/api/users/{member.id}/activate")
    db.refresh(member)
    assert member.approved_at == first

    listed = {u["id"]: u["approved_at"] for u in client.get("/api/users").json()}
    assert all(listed.values())


def test_deny_removes_a_pending_registration(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    pending = make_user("Pending", is_active=False)

    r = client_as(admin).delete(f"/api/users/{pending.id}/deny")

    assert r.status_code == 200, r.text
    assert db.get(User, pending.id) is None


def test_deny_refuses_a_deactivated_member(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    member = make_user("Member")
    _set_balance(db, member, "-3.00")
    client = client_as(admin)
    client.put(f"/api/users/{member.id}/deactivate")

    r = client.delete(f"/api/users/{member.id}/deny")

    assert r.status_code == 409
    assert "approved before" in r.json()["detail"]
    db.expire_all()
    assert db.get(User, member.id) is not None
    assert db.query(Transaction).filter(Transaction.user_id == member.id).count() == 1


def test_deny_refuses_a_user_with_history_even_if_never_approved(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    odd = make_user("Odd", is_active=False)
    _set_balance(db, odd, "-1.00")

    r = client_as(admin).delete(f"/api/users/{odd.id}/deny")

    assert r.status_code == 409
    assert "history" in r.json()["detail"]


def test_admin_list_includes_open_fiscal_debt_total(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    alice = make_user("Alice")
    bob = make_user("Bob")
    period = FiscalPeriod(started_at=datetime(2026, 9, 1))
    db.add(period)
    db.flush()
    for user, amount, status in (
        (alice, "10.00", "unpaid"),
        (alice, "5.50", "payment_pending"),
        (alice, "99.00", "paid"),
        (bob, "3.00", "paid"),
    ):
        db.add(FiscalDebt(fiscal_period_id=period.id, user_id=user.id, amount=Decimal(amount), status=status))
    db.commit()

    listed = {u["id"]: u["fiscal_debt_total"] for u in client_as(admin).get("/api/users").json()}

    assert listed == {admin.id: 0.0, alice.id: 15.5, bob.id: 0.0}


@pytest.mark.parametrize("path", ["/api/leaderboard", "/api/products"])
def test_only_active_members_can_read_members_and_products(make_user, make_product, client_as, path):
    make_product("Beer", 1.0)
    alice = make_user("Alice")
    pending = make_user("Pekka", is_active=False)
    deactivated = make_user("Dana")
    client_as(make_user("Admin", is_admin=True)).put(f"/api/users/{deactivated.id}/deactivate")

    assert client_as(alice).get(path).status_code == 200
    for outsider in (pending, deactivated):
        r = client_as(outsider).get(path)
        assert r.status_code == 403, (outsider.first_name, r.text)


def test_a_pending_user_can_still_read_their_own_status(make_user, client_as):
    pending = make_user("Pekka", is_active=False)

    r = client_as(pending).get("/api/me")

    assert r.status_code == 200
    assert r.json()["is_active"] is False
