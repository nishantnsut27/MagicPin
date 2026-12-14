"""Application orchestration: reserve -> compose without locks -> validate -> commit.

HTTP handlers delegate here. The shared lock protects cross-store invariants;
individual stores retain their own locks for direct use and health reads.
"""
import logging
import threading
import time
from collections import Counter
from typing import Any

from app.config import Settings
from app.core.composer import FallbackComposer
from app.core.groq_composer import GroqComposer
from app.core.reply_engine import ReplyEngine
from app.core.trigger_engine import TriggerEngine
from app.core.validation import extract_urls, safe_public_text, sanitize_tick_actions
from app.schemas import Action
from app.services.groq import GroqClient
from app.services.jev import JevClient
from app.stores.context_store import ContextStore
from app.stores.conversation_store import Conversation, ConversationStore
from app.stores.engagement_store import EngagementStore

logger = logging.getLogger("vera")


def build_composer(settings: Settings) -> Any:
    if settings.composer_backend == "groq" and settings.groq_api_keys:
        return GroqComposer(
            GroqClient(
                api_keys=settings.groq_api_keys,
                model=settings.groq_model,
                base_url=settings.groq_base_url,
                timeout_seconds=settings.groq_timeout_seconds,
            ),
            max_concurrency=settings.groq_max_concurrency,
        )
    return FallbackComposer()


def build_jev_client(settings: Settings) -> JevClient:
    return JevClient(
        api_key=settings.openrouter_api_key,
        model=settings.jev_model,
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.jev_timeout_seconds,
        enabled=settings.jev_enabled,
    )


class EngagementService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.started_at = time.monotonic()
        self.lock = threading.RLock()
        self.revision = 0
        self.contexts = ContextStore()
        self.conversations = ConversationStore()
        self.engagements = EngagementStore()
        self.composer = build_composer(settings)
        self.jev_client = build_jev_client(settings)
        self.trigger_engine = TriggerEngine(self.contexts, self.conversations, self.engagements, settings)
        self.reply_engine = ReplyEngine(
            self.contexts,
            self.conversations,
            self.engagements,
            self.composer,
            lock=self.lock,
            revision=lambda: self.revision,
            jev_client=self.jev_client,
        )
        self._reservations: dict[tuple[str, str | None], object] = {}
        self.metrics: Counter[str] = Counter()

    def push_context(self, scope: str, context_id: str, version: int, payload: dict, timestamp: str) -> tuple[int, dict]:
        with self.lock:
            before = self.contexts.version_of(scope, context_id)
            accepted, current = self.contexts.apply(scope, context_id, version, payload, timestamp)
            if not accepted:
                return 409, {"accepted": False, "reason": "stale_version", "current_version": current}
            if before != version:
                self.revision += 1
                if hasattr(self.composer, "clear"):
                    self.composer.clear(reset_metrics=False)
            stored = self.contexts.get(scope, context_id)
            return 200, {"accepted": True, "ack_id": f"ack_{scope}_{context_id}_v{version}", "stored_at": stored.delivered_at}

    def tick(self, trigger_ids: list[str], now: str) -> list[Action]:
        deadline = time.monotonic() + 8.0
        token = object()
        with self.lock:
            self.conversations.expire_waits(now)
            revision = self.revision
            selected = []
            for decision in self.trigger_engine.decide(trigger_ids, now):
                pair = (decision.merchant["merchant_id"], decision.customer_id)
                if pair in self._reservations:
                    continue
                self._reservations[pair] = token
                cid = self.conversations.new_conversation_id(now, pair[0], decision.kind)
                selected.append((decision, pair, cid))
        actions = []
        try:
            for decision, pair, cid in selected:
                try:
                    raw = self.composer.compose_proactive(decision, cid, now, deadline=deadline)
                    clean = sanitize_tick_actions([raw], 1)
                    allowed_urls = extract_urls({
                        "facts": decision.facts,
                        "merchant": decision.merchant,
                        "category": decision.category or {},
                        "customer": decision.customer or {},
                    })
                    if not clean or not safe_public_text(clean[0]["body"], decision.category, allowed_urls=allowed_urls):
                        self.metrics["unsafe_action"] += 1
                        continue
                    item = clean[0]
                    # One approved template shape: {{1}} is the complete body.
                    item["template_params"] = [item["body"]]
                    action = Action(**item)
                    with self.lock:
                        # Updates/teardown invalidate snapshots. Recheck opt-out,
                        # suppression and conversation state before recording a send.
                        if revision != self.revision or self.trigger_engine.evaluate_one(item["trigger_id"], now) is None:
                            self.metrics["stale_action"] += 1
                            continue
                        if self.engagements.body_seen_for_merchant(pair[0], item["body"]):
                            self.metrics["duplicate_action"] += 1
                            continue
                        history = decision.merchant.get("conversation_history") or []
                        if any(isinstance(t, dict) and t.get("from") in ("vera", "bot") and t.get("body") == item["body"] for t in history):
                            continue
                        conv = Conversation(conversation_id=cid, merchant_id=pair[0], customer_id=pair[1],
                            trigger_id=item["trigger_id"], send_as=item["send_as"], created_at=now, updated_at=now,
                            meta={"kind": decision.kind, "suppression_key": item["suppression_key"]})
                        self.conversations.create(conv)
                        self.conversations.record_outbound(conv, {"action": "send", "body": item["body"], "cta": item["cta"]}, now)
                        self.engagements.record_send(pair[0], item["suppression_key"], item["trigger_id"], item["body"])
                        actions.append(action)
                        self.metrics["actions_sent"] += 1
                except Exception:
                    # Failure of one candidate must not discard other valid actions.
                    self.metrics["composition_error"] += 1
                    logger.warning("composition_error; candidate skipped")
        finally:
            with self.lock:
                for _, pair, _ in selected:
                    if self._reservations.get(pair) is token:
                        del self._reservations[pair]
        return actions

    def wipe(self) -> None:
        with self.lock:
            self.revision += 1
            self.contexts.clear()
            self.conversations.clear()
            self.engagements.clear()
            self._reservations.clear()
            self.metrics.clear()
            if hasattr(self.composer, "clear"):
                self.composer.clear()
