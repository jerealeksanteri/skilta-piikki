import logging
from string import Formatter

from sqlalchemy.orm import Session

from app.models.message_template import MessageTemplate
from app.models.user import User
from app.services.telegram_bot import send_message

logger = logging.getLogger(__name__)

# The placeholders each event's template may use, as its callers fill them in.
EVENT_VARIABLES: dict[str, tuple[str, ...]] = {
    "fiscal_period_closed": ("user", "amount"),
    "user_approved": ("user",),
    "payment_approved": ("user", "amount"),
    "payment_rejected": ("user", "amount"),
    "user_deactivated": ("user",),
    "user_promoted": ("user",),
    "user_demoted": ("user",),
    "debt_payment_approved": ("user", "amount"),
    "debt_payment_rejected": ("user", "amount"),
    "reward_granted": ("user", "reward_name", "amount"),
}


class TemplateError(ValueError):
    """A template that can't be rendered; the message says why, for the admin."""


def _parse(event_type: str, template: str) -> list[tuple[str, str | None]]:
    """Split a template into (literal text, placeholder name or None) parts.

    Only bare {name} placeholders the event provides are allowed; {{ and }}
    are literal braces. No positional fields, attribute or index access,
    conversions or format specs, so the text can't reach into the values.
    """
    allowed = EVENT_VARIABLES.get(event_type, ())
    try:
        fields = list(Formatter().parse(template))
    except ValueError as e:
        raise TemplateError("Unmatched { or }. Write {{ or }} for a literal brace.") from e

    parts: list[tuple[str, str | None]] = []
    for literal, name, spec, conversion in fields:
        if name is None:
            parts.append((literal, None))
            continue
        if name == "":
            raise TemplateError("Every placeholder needs a name, like {user}.")
        if conversion or spec or name not in allowed:
            written = "{" + name + (f"!{conversion}" if conversion else "") + (f":{spec}" if spec else "") + "}"
            can_use = ", ".join("{" + v + "}" for v in allowed)
            hint = f"This message can use: {can_use}." if allowed else "This message has no placeholders."
            raise TemplateError(f"Unknown placeholder {written}. {hint}")
        parts.append((literal, name))
    return parts


def template_error(event_type: str, template: str) -> str | None:
    """Why this template can't be used for the event, or None if it's fine."""
    try:
        _parse(event_type, template)
    except TemplateError as e:
        return str(e)
    return None


def render(event_type: str, template: str, variables: dict) -> str:
    """The message text; raises TemplateError if the template is broken."""
    text = []
    for literal, name in _parse(event_type, template):
        text.append(literal)
        if name is not None:
            if name not in variables:
                raise TemplateError(f"No value for {{{name}}}")
            text.append(str(variables[name]))
    return "".join(text)


def _active_template(db: Session, event_type: str) -> MessageTemplate | None:
    return (
        db.query(MessageTemplate)
        .filter(MessageTemplate.event_type == event_type, MessageTemplate.is_active == True)  # noqa: E712
        .first()
    )


def send_event_message(db: Session, event_type: str, user: User, variables: dict) -> bool:
    template = _active_template(db, event_type)
    if not template or user.deleted_at is not None:  # a deleted member's telegram_id isn't real
        return False

    # A template saved before it was checked on save can still be broken. Skip
    # the message rather than fail the action that sent it, which has already
    # been committed.
    try:
        text = render(event_type, template.template, variables)
    except TemplateError as e:
        logger.error("Not sending '%s': its template is broken (%s)", event_type, e)
        return False

    return send_message(user.telegram_id, text)


def send_bulk_event_message(db: Session, event_type: str, users_and_vars: list[tuple[User, dict]]) -> int:
    template = _active_template(db, event_type)
    if not template:
        return 0

    sent = 0
    for user, variables in users_and_vars:
        if user.deleted_at is not None:
            continue
        try:
            text = render(event_type, template.template, variables)
        except TemplateError as e:
            logger.error("Not sending '%s' to user %s: its template is broken (%s)", event_type, user.id, e)
            continue
        if send_message(user.telegram_id, text):
            sent += 1
    return sent
