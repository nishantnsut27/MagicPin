"""HTTP contract only; engagement transactions live in services.engagement."""
import json
import logging
import time
import uuid
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import schemas
from app.config import Settings, load_settings
from app.core.validation import sanitize_reply
from app.services.engagement import EngagementService, build_composer

VALID_SCOPES = ("category", "merchant", "customer", "trigger")
AppState = EngagementService  # Existing application/test integration point.
logger = logging.getLogger("vera")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or load_settings()
    state = AppState(settings)
    app = FastAPI(title="Vera Engagement Engine")
    app.state.vera = state

    @app.middleware("http")
    async def request_tracing(request: Request, call_next: Any) -> Any:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        start = time.monotonic()
        response = await call_next(request)
        latency_ms = (time.monotonic() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "http_request id=%s method=%s path=%s status=%d latency_ms=%.1f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            latency_ms,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request_handler(request: Any, exc: RequestValidationError) -> JSONResponse:
        # Pydantic errors contain raw input; never echo those values.
        return JSONResponse(status_code=400, content={"accepted": False, "reason": "invalid_request",
            "details": "request fields have invalid types, lengths or timestamps"})

    @app.exception_handler(Exception)
    async def internal_error_handler(request: Any, exc: Exception) -> JSONResponse:
        logger.error("internal_error; request rejected")
        return JSONResponse(status_code=500, content={"status": "error", "reason": "internal_error"})

    @app.post("/v1/context")
    def push_context(request: schemas.ContextPushRequest) -> Any:
        if request.scope not in VALID_SCOPES:
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "invalid_scope"})
        if len(json.dumps(request.payload, ensure_ascii=False).encode("utf-8")) > settings.max_context_payload_bytes:
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "payload_too_large"})
        payload = dict(request.payload)
        identity_key = {"merchant": "merchant_id", "customer": "customer_id", "category": "slug", "trigger": "id"}[request.scope]
        if payload.get(identity_key) not in (None, request.context_id):
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "context_id_mismatch"})
        payload[identity_key] = request.context_id
        reason = _payload_shape_error(payload)
        if reason:
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "invalid_payload", "details": reason})
        status, body = state.push_context(request.scope, request.context_id, request.version, payload, request.delivered_at or _now_iso())
        return JSONResponse(status_code=status, content=body)

    @app.post("/v1/tick")
    def tick(request: schemas.TickRequest) -> Any:
        return schemas.TickResponse(actions=state.tick(request.available_triggers, request.now))

    @app.post("/v1/reply")
    def reply(request: schemas.ReplyRequest) -> Any:
        if request.from_role not in ("merchant", "customer"):
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "invalid_from_role"})
        if not request.message.strip():
            return JSONResponse(status_code=400, content={"accepted": False, "reason": "invalid_request"})
        try:
            raw = state.reply_engine.handle(request.conversation_id, request.merchant_id, request.customer_id,
                request.from_role, request.message, request.received_at or _now_iso(), request.turn_number)
            return _reply_model(sanitize_reply(raw))
        except Exception:
            logger.warning("reply_error; ending safely")
            return schemas.EndReply(action="end", rationale="unable to continue safely")

    @app.get("/v1/healthz")
    async def healthz() -> Any:
        return schemas.HealthResponse(status="ok", uptime_seconds=int(time.monotonic() - state.started_at),
            contexts_loaded=schemas.ContextsLoaded(**state.contexts.counts()))

    @app.get("/v1/metadata")
    async def metadata() -> Any:
        if hasattr(state.composer, "client"):
            actual_model = settings.groq_model
            if getattr(state, "jev_client", None) is not None and state.jev_client.is_configured:
                actual_model = f"{settings.groq_model}+{settings.jev_model}"
        else:
            actual_model = "deterministic-fallback"
        return schemas.MetadataResponse(team_name=settings.team_name, team_members=list(settings.team_members),
            model=actual_model, approach=settings.approach, contact_email=settings.contact_email,
            version=settings.app_version, submitted_at=settings.submitted_at)

    @app.post("/v1/teardown")
    def teardown() -> Any:
        state.wipe()
        return schemas.TeardownResponse(status="ok", torn_down=True)

    return app


def _payload_shape_error(payload: dict) -> str:
    for key in ("identity", "voice", "performance", "subscription", "customer_aggregate", "relationship", "preferences", "consent", "payload"):
        if key in payload and payload[key] is not None and not isinstance(payload[key], dict):
            return f"{key} must be an object"
    for key in ("offers", "digest", "conversation_history", "review_themes", "signals", "offer_catalog"):
        if key in payload and payload[key] is not None and not isinstance(payload[key], list):
            return f"{key} must be an array"
    return ""


def _reply_model(clean: dict[str, Any]) -> Any:
    return {"send": schemas.SendReply, "wait": schemas.WaitReply, "end": schemas.EndReply}[clean["action"]](**clean)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


app = create_app()
