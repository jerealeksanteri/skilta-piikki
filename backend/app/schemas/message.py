from pydantic import BaseModel


class MessageTemplateOut(BaseModel):
    id: int
    event_type: str
    template: str
    is_active: bool
    # The placeholders this event's template may use, e.g. ["user", "amount"].
    variables: list[str] = []
    # Why the stored template can't be sent (saved before templates were
    # checked), or None. Its message is skipped until it's fixed.
    problem: str | None = None

    model_config = {"from_attributes": True}


class MessageTemplateUpdate(BaseModel):
    template: str | None = None
    is_active: bool | None = None
