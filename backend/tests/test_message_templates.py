import pytest

from app.models.message_template import MessageTemplate
from app.services.messaging import send_bulk_event_message, send_event_message


@pytest.fixture
def outbox(monkeypatch):
    """Messages the bot would send, as (telegram_id, text)."""
    sent = []
    monkeypatch.setattr(
        "app.services.messaging.send_message", lambda chat_id, text, **_: sent.append((chat_id, text)) or True
    )
    return sent


def _template(db, event_type: str, text: str) -> MessageTemplate:
    tpl = MessageTemplate(event_type=event_type, template=text, is_active=True)
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


# Rendering: a broken template already in the database never breaks the action.


@pytest.mark.parametrize(
    "text",
    [
        "Hello {user",  # unmatched brace
        "Hello {user}}",  # single closing brace
        "Hello {name}",  # unknown placeholder
        "Hello {0}",  # positional
        "Hello {user.upper}",  # attribute access
        "Paid {amount:q}",  # bad format spec
    ],
)
def test_broken_template_skips_the_message(db, make_user, outbox, text):
    alice = make_user("Alice")
    _template(db, "payment_approved", text)

    assert send_event_message(db, "payment_approved", alice, {"user": "Alice", "amount": "10.00"}) is False
    assert outbox == []


def test_broken_template_skips_bulk_messages(db, make_user, outbox):
    alice, bob = make_user("Alice"), make_user("Bob")
    _template(db, "fiscal_period_closed", "Dear {user, you owe {amount}")

    sent = send_bulk_event_message(
        db, "fiscal_period_closed", [(u, {"user": u.first_name, "amount": "5.00"}) for u in (alice, bob)]
    )

    assert sent == 0
    assert outbox == []


def test_approving_a_member_with_a_broken_template_still_works(db, make_user, client_as, outbox):
    admin = make_user("Admin", is_admin=True)
    pending = make_user("Pekka", is_active=False)
    _template(db, "user_approved", "Hello {user")

    r = client_as(admin).put(f"/api/users/{pending.id}/activate")

    assert r.status_code == 200, r.text
    db.refresh(pending)
    assert pending.is_active is True
    assert outbox == []


def test_literal_braces_and_known_placeholders_render(db, make_user, outbox):
    alice = make_user("Alice")
    _template(db, "payment_approved", "{{ok}} {user}: +{amount} €")

    assert send_event_message(db, "payment_approved", alice, {"user": "Alice", "amount": "10.00"}) is True
    assert outbox == [(alice.telegram_id, "{ok} Alice: +10.00 €")]


# Saving: the admin is told what's wrong instead of the template being stored.


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("Hello {user", "Unmatched"),
        ("Hello user}", "Unmatched"),
        ("Hello {name}", "{name}"),
        ("Hello {}", "name"),
        ("Hello {0}", "{0}"),
        ("Hello {user.__class__}", "{user.__class__}"),
        ("Hello {user!r}", "{user!r}"),
        ("Paid {amount:q}", "{amount:q}"),
        ("Reward {reward_name}", "{reward_name}"),  # only reward_granted has it
    ],
)
def test_saving_a_broken_template_is_refused(db, make_user, client_as, text, error):
    admin = make_user("Admin", is_admin=True)
    tpl = _template(db, "payment_approved", "Your payment of {amount} € has been approved!")

    r = client_as(admin).put(f"/api/message-templates/{tpl.id}", json={"template": text})

    assert r.status_code == 400, r.text
    assert error in r.json()["detail"]
    db.refresh(tpl)
    assert tpl.template == "Your payment of {amount} € has been approved!"


def test_the_error_lists_the_event_placeholders(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    tpl = _template(db, "reward_granted", "x")

    r = client_as(admin).put(f"/api/message-templates/{tpl.id}", json={"template": "{bonus}"})

    assert r.status_code == 400
    assert "{user}, {reward_name}, {amount}" in r.json()["detail"]


def test_saving_a_valid_template_works(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    tpl = _template(db, "reward_granted", "x")

    text = "🎁 {user}: {reward_name} (+{amount} €) {{yay}}"
    r = client_as(admin).put(f"/api/message-templates/{tpl.id}", json={"template": text})

    assert r.status_code == 200, r.text
    assert r.json()["template"] == text


def test_a_stored_broken_template_can_still_be_switched_off(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    tpl = _template(db, "user_approved", "Hello {user")

    r = client_as(admin).put(f"/api/message-templates/{tpl.id}", json={"is_active": False})

    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False


def test_the_list_shows_placeholders_and_flags_broken_templates(db, make_user, client_as):
    admin = make_user("Admin", is_admin=True)
    _template(db, "reward_granted", "🎁 {user}: {reward_name}")
    _template(db, "user_approved", "Hello {user")

    by_event = {t["event_type"]: t for t in client_as(admin).get("/api/message-templates").json()}

    assert by_event["reward_granted"]["variables"] == ["user", "reward_name", "amount"]
    assert by_event["reward_granted"]["problem"] is None
    assert by_event["user_approved"]["variables"] == ["user"]
    assert "Unmatched" in by_event["user_approved"]["problem"]
