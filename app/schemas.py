from typing import Any, Literal, Optional, Union

from datetime import datetime
from pydantic import BaseModel, Field, field_validator


class TimestampRequest(BaseModel):
    @field_validator("now", "received_at", "delivered_at", check_fields=False)
    @classmethod
    def valid_timestamp(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("timestamp must include timezone")
        return value


class ContextPushRequest(TimestampRequest):
    scope: str
    context_id: str = Field(min_length=1, max_length=512, pattern=r"\S")
    version: int = Field(strict=True, ge=0)
    payload: dict[str, Any]
    delivered_at: Optional[str] = None


class TickRequest(TimestampRequest):
    now: str
    available_triggers: list[str] = Field(default_factory=list)


class ReplyRequest(TimestampRequest):
    conversation_id: str = Field(min_length=1, max_length=512, pattern=r"\S")
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str
    message: str = Field(min_length=1, max_length=20000)
    received_at: Optional[str] = None
    turn_number: int = Field(default=1, strict=True, ge=1)


class ContextAccepted(BaseModel):
    accepted: Literal[True]
    ack_id: str
    stored_at: str


class ContextRejected(BaseModel):
    accepted: Literal[False]
    reason: str
    current_version: Optional[int] = None
    details: Optional[str] = None


class Action(BaseModel):
    conversation_id: str
    merchant_id: str
    customer_id: Optional[str] = None
    send_as: Literal["vera", "merchant_on_behalf"]
    trigger_id: Optional[str] = None
    template_name: Optional[str] = None
    template_params: Optional[list[str]] = None
    body: str
    cta: str
    suppression_key: Optional[str] = None
    rationale: str


class TickResponse(BaseModel):
    actions: list[Action]


class SendReply(BaseModel):
    action: Literal["send"]
    body: str
    cta: str
    rationale: str


class WaitReply(BaseModel):
    action: Literal["wait"]
    wait_seconds: int
    rationale: str


class EndReply(BaseModel):
    action: Literal["end"]
    rationale: str


ReplyResponse = Union[SendReply, WaitReply, EndReply]


class ContextsLoaded(BaseModel):
    category: int
    merchant: int
    customer: int
    trigger: int


class HealthResponse(BaseModel):
    status: str
    uptime_seconds: int
    contexts_loaded: ContextsLoaded


class MetadataResponse(BaseModel):
    team_name: str
    team_members: list[str]
    model: str
    approach: str
    contact_email: str
    version: str
    submitted_at: str


class TeardownResponse(BaseModel):
    status: str
    torn_down: bool
