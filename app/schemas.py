from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field


class ContextPushRequest(BaseModel):
    scope: str
    context_id: str = Field(min_length=1)
    version: int
    payload: dict[str, Any]
    delivered_at: Optional[str] = None


class TickRequest(BaseModel):
    now: str
    available_triggers: list[str] = Field(default_factory=list)


class ReplyRequest(BaseModel):
    conversation_id: str = Field(min_length=1)
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str
    message: str
    received_at: Optional[str] = None
    turn_number: int = 1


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
