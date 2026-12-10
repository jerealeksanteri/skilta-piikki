from decimal import Decimal

from app.models.audit_log import AuditLog
from app.models.transaction import Transaction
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
