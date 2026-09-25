import json
import time
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app import schemas
from app.config import Settings, load_settings
from app.core.composer import FallbackComposer
from app.core.groq_composer import GroqComposer
from app.core.reply_engine import ReplyEngine
from app.core.trigger_engine import TriggerEngine
from app.core.validation import sanitize_reply, sanitize_tick_actions
from app.services.groq import GroqClient
from app.stores.context_store import ContextStore
from app.stores.conversation_store import Conversation, ConversationStore
from app.stores.engagement_store import EngagementStore

VALID_SCOPES = ("category", "merchant", "customer", "trigger")


def build_composer(settings: Settings) -> Any:
    if settings.composer_backend == "groq" and settings.groq_api_key:
        client = GroqClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            base_url=settings.groq_base_url,
            timeout_seconds=settings.groq_timeout_seconds,
        )
        return GroqComposer(client)
    return FallbackComposer()


class AppState:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.started_at = time.time()
        self.contexts = ContextStore()
        self.conversations = ConversationStore()
        self.engagements = EngagementStore()
        self.composer = build_composer(settings)
        self.trigger_engine = TriggerEngine(self.contexts, self.conversations, self.engagements, settings)
        self.reply_engine = ReplyEngine(self.contexts, self.conversations, self.engagements, self.composer)

    def wipe(self) -> None:
        self.contexts.clear()
        self.conversations.clear()
        self.engagements.clear()


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or load_settings()
    state = AppState(settings)
    app = FastAPI(title="Vera Engagement Engine")
    app.state.vera = state

    @app.exception_handler(RequestValidationError)
    async def invalid_request_handler(request: Any, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"accepted": False, "reason": "invalid_request", "details": str(exc.errors()[:3])[:400]},
        )

    @app.exception_handler(Exception)
    async def internal_error_handler(request: Any, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"status": "error", "reason": "internal_error"})

    @app.post("/v1/context")
    def push_context(request: schemas.ContextPushRequest) -> Any:
        if request.scope not in VALID_SCOPES:
            return JSONResponse(
                status_code=400,
                content=schemas.ContextRejected(
                    accepted=False, reason="invalid_scope", details=f"unknown scope: {request.scope}"
                ).model_dump(),
            )
        payload_bytes = len(json.dumps(request.payload, default=str).encode("utf-8"))
        if payload_bytes > settings.max_context_payload_bytes:
            return JSONResponse(
                status_code=400,
                content=schemas.ContextRejected(
                    accepted=False, reason="payload_too_large", details=f"{payload_bytes} bytes exceeds limit"
                ).model_dump(),
            )
        delivered_at = request.delivered_at or _now_iso()
        accepted, current_version = state.contexts.apply(
            request.scope, request.context_id, request.version, request.payload, delivered_at
        )
        if not accepted:
            return JSONResponse(
                status_code=409,
                content=schemas.ContextRejected(
                    accepted=False, reason="stale_version", current_version=current_version
                ).model_dump(),
            )
        return schemas.ContextAccepted(
            accepted=True,
            ack_id=f"ack_{request.scope}_{request.context_id}_v{request.version}",
            stored_at=delivered_at,
        )

    @app.post("/v1/tick")
    def tick(request: schemas.TickRequest) -> Any:
        try:
            decisions = state.trigger_engine.decide(request.available_triggers, request.now)
            raw_actions: list[dict[str, Any]] = []
            for decision in decisions:
                conversation_id = state.conversations.new_conversation_id(
                    request.now, str(decision.merchant.get("merchant_id", "")), decision.kind
                )
                raw = state.composer.compose_proactive(decision, conversation_id, request.now)
                raw_actions.append(raw)
            clean = sanitize_tick_actions(raw_actions, settings.max_actions_per_tick)
            actions = []
            for item in clean:
                try:
                    model = schemas.Action(**item)
                except ValidationError:
                    continue
                actions.append(model)
                conversation = Conversation(
                    conversation_id=item["conversation_id"],
                    merchant_id=item["merchant_id"],
                    customer_id=item.get("customer_id"),
                    trigger_id=item.get("trigger_id"),
                    send_as=item["send_as"],
                    created_at=request.now,
                    updated_at=request.now,
                    meta={
                        "kind": str(item.get("template_name", "")).replace("vera_", "", 1),
                        "suppression_key": item.get("suppression_key"),
                        "facts": item.get("_facts", []),
                        "slot": _slot_from_facts(item.get("_facts", [])),
                    },
                )
                state.conversations.create(conversation)
                state.engagements.record_send(
                    item["merchant_id"],
                    item.get("suppression_key"),
                    item.get("trigger_id"),
                    item.get("body", ""),
                )
            return schemas.TickResponse(actions=actions)
        except Exception:
            return schemas.TickResponse(actions=[])

    @app.post("/v1/reply")
    def reply(request: schemas.ReplyRequest) -> Any:
        if request.from_role not in ("merchant", "customer"):
            return JSONResponse(
                status_code=400,
                content={"accepted": False, "reason": "invalid_from_role", "details": request.from_role},
            )
        if not str(request.message or "").strip():
            return JSONResponse(
                status_code=400,
                content={"accepted": False, "reason": "invalid_request", "details": "message is empty"},
            )
        try:
            raw = state.reply_engine.handle(
                request.conversation_id,
                request.merchant_id,
                request.customer_id,
                request.from_role,
                request.message,
                request.received_at or _now_iso(),
                request.turn_number,
            )
        except Exception:
            raw = {"action": "end", "rationale": "internal error; ending conversation safely"}
        clean = sanitize_reply(raw)
        try:
            return _reply_model(clean)
        except ValidationError:
            return schemas.EndReply(action="end", rationale="response failed validation")

    @app.get("/v1/healthz")
    def healthz() -> Any:
        return schemas.HealthResponse(
            status="ok",
            uptime_seconds=int(time.time() - state.started_at),
            contexts_loaded=schemas.ContextsLoaded(**state.contexts.counts()),
        )

    @app.get("/v1/metadata")
    def metadata() -> Any:
        return schemas.MetadataResponse(
            team_name=settings.team_name,
            team_members=list(settings.team_members),
            model=settings.model_label,
            approach=settings.approach,
            contact_email=settings.contact_email,
            version=settings.app_version,
            submitted_at=settings.submitted_at,
        )

    @app.post("/v1/teardown")
    @app.get("/v1/teardown")
    def teardown() -> Any:
        state.wipe()
        return schemas.TeardownResponse(status="ok", torn_down=True)

    return app


def _slot_from_facts(facts: list[Any]) -> str:
    for fact in facts:
        text = str(fact.get("text", "")) if isinstance(fact, dict) else ""
        if text.startswith("next opening "):
            return text.replace("next opening ", "", 1)
    return ""


def _reply_model(clean: dict[str, Any]) -> Any:
    action = clean.get("action")
    if action == "send":
        return schemas.SendReply(**clean)
    if action == "wait":
        return schemas.WaitReply(**clean)
    return schemas.EndReply(**clean)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


app = create_app(load_settings())
