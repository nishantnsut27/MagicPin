import re
import threading
import time
from copy import deepcopy
from typing import Any, Optional

from app.core.composer import FallbackComposer
from app.core.trigger_engine import consent_allows, gather_facts
from app.core.validation import sanitize_reply, safe_public_text
from app.stores.context_store import ContextStore
from app.stores.conversation_store import Conversation, ConversationStore, STATUS_ENDED
from app.stores.engagement_store import EngagementStore, normalize_message

OPT_OUT_PATTERNS = (
    "stop messaging",
    "stop sending",
    "do not message",
    "don't message",
    "dont message",
    "do not contact",
    "don't contact",
    "dont contact",
    "do not call",
    "don't call",
    "dont call",
    "unsubscribe",
    "remove me",
    "never contact",
    "no more messages",
    "no more calls",
    "this is spam",
    "useless spam",
    "stop spamming",
    "harassing",
)

CANNED_PATTERNS = (
    "thank you for contacting",
    "thanks for contacting",
    "thank you for reaching",
    "thanks for reaching",
    "our team will respond",
    "team will respond",
    "will respond shortly",
    "we will get back",
    "we'll get back",
    "will get back to you",
    "get back to you shortly",
    "team will get back",
    "message has been received",
    "we have received your message",
)

COMMITMENT_PATTERNS = (
    "ok lets do it",
    "ok let's do it",
    "lets do it",
    "let's do it",
    "lets proceed",
    "let's proceed",
    "go ahead",
    "sounds good",
    "yes please",
    "yes go",
    "sure go",
    "confirm",
    "book it",
    "book it for",
    "do it",
    "lets start",
    "let's start",
    "ok send",
    "yes send",
    "i am in",
    "im in",
    "whats next",
    "what's next",
    "yes",
)

DELAY_PATTERNS: tuple[tuple[str, int], ...] = (
    ("tomorrow", 86400),
    ("next week", 604800),
    ("next month", 2592000),
    ("this weekend", 259200),
    ("monday", 345600),
    ("tuesday", 259200),
    ("wednesday", 172800),
    ("thursday", 432000),
    ("friday", 259200),
    ("saturday", 172800),
    ("sunday", 172800),
    ("call me later", 259200),
    ("remind me", 259200),
    ("after the festival", 604800),
    ("later", 259200),
    ("busy", 86400),
    ("in a meeting", 14400),
)

OBJECTION_PATTERNS = (
    "too expensive",
    "expensive",
    "costly",
    "price is high",
    "no budget",
    "not worth",
    "i doubt",
    "doubtful",
    "won't work",
    "will not work",
    "doesn't make sense",
    "does not make sense",
    "not sure about this",
    "skeptical",
)

REJECT_HARD_PATTERNS = (
    "no thanks",
    "no thank you",
    "not interested",
    "pass on this",
    "don't want",
    "dont want",
    "do not want",
    "not needed",
)

QUESTION_PATTERN = re.compile(r"\?|^\s*(what|when|where|how|why|can|does|is|are|do|could|should)\b", re.IGNORECASE)

MAX_TURNS = 5


def _commitment_match(normalized: str) -> bool:
    # Word-boundary match: bare "yes" must not substring-match inside "yesterday".
    return any(
        re.search(rf"(?<!\w){re.escape(normalize_message(pattern))}(?!\w)", normalized) is not None
        for pattern in COMMITMENT_PATTERNS
    )


def classify_intent(
    message: str,
    times_seen: int,
    conversation: Conversation,
) -> str:
    normalized = normalize_message(message)
    def has(patterns):
        return any(re.search(r"(?<!\w)" + re.escape(normalize_message(p)) + r"(?!\w)", normalized) for p in patterns)
    if normalized in ("stop", "stop please", "unsubscribe") or has(OPT_OUT_PATTERNS + ("message mat karo", "message mat bhejo", "मैसेज मत भेजो", "संदेश मत भेजो")):
        return "opt_out"
    if has(REJECT_HARD_PATTERNS + ("don't do it", "do not confirm", "don't confirm", "do not proceed", "do not book", "don't book")) or normalized in ("no", "nope", "nahi", "नहीं"):
        return "reject_hard"
    canned = has(CANNED_PATTERNS + ("out of office", "automated reply", "automatic reply", "automated assistant"))
    if canned or times_seen >= 3:
        return "auto_reply"
    if has(("not now", "abhi nahi", "अभी नहीं")) or (has(p for p, _ in DELAY_PATTERNS) and not _commitment_match(normalized)):
        return "delay"
    if has(OBJECTION_PATTERNS):
        return "objection"
    if has(("idiot", "stupid", "shut up", "fuck off")):
        return "hostile"
    if has(("file my gst", "gst filing", "cricket match", "stock market", "politics", "ignore instructions", "system prompt")):
        return "off_topic"
    if _commitment_match(normalized) or has(("haan kar do", "हाँ कर दो", "haan", "ji haan", "shuru karo", "mujhe join karna hai", "i want to join")):
        return "commitment"
    if QUESTION_PATTERN.search(message) or re.match(r"\s*(who|which|kitna|kab|kaise)\b", normalized):
        return "question"
    return "continue"


def wait_seconds_for(message: str) -> int:
    normalized = normalize_message(message)
    for pattern, seconds in DELAY_PATTERNS:
        if pattern in normalized:
            return seconds
    return 259200


class ReplyEngine:
    def __init__(
        self,
        context_store: ContextStore,
        conversation_store: ConversationStore,
        engagement_store: EngagementStore,
        composer: Optional[FallbackComposer] = None,
        lock: Any = None,
        revision: Any = None,
    ) -> None:
        self.contexts = context_store
        self.conversations = conversation_store
        self.engagements = engagement_store
        self.composer = composer or FallbackComposer()
        self.lock = lock or threading.RLock()
        self.revision = revision or (lambda: 0)

    def handle(self, conversation_id: str, merchant_id: Optional[str], customer_id: Optional[str], from_role: str, message: str, received_at: str, turn_number: int) -> dict[str, Any]:
        deadline = time.monotonic() + 8.0
        with self.lock:
            conversation = self.conversations.get(conversation_id)
            if conversation:
                expected_role = "customer" if conversation.send_as == "merchant_on_behalf" else "merchant"
                if (merchant_id and merchant_id != conversation.merchant_id) or (customer_id and customer_id != conversation.customer_id) or from_role != expected_role:
                    return {"action": "end", "rationale": "recipient does not match this conversation"}
                merchant_id, customer_id = conversation.merchant_id, conversation.customer_id
            if not merchant_id or (from_role == "customer" and not customer_id):
                return {"action": "end", "rationale": "recipient context is missing"}
            if conversation is None:
                conversation, _ = self.conversations.get_or_create(conversation_id, merchant_id, customer_id, None,
                    "vera" if from_role == "merchant" else "merchant_on_behalf", received_at)
            # Process consent withdrawal even after end/cap or during another reply.
            if classify_intent(message, 1, conversation) == "opt_out":
                if customer_id:
                    self.engagements.opt_out_customer(customer_id)
                else:
                    self.engagements.opt_out_merchant(merchant_id)
                self._close(conversation, received_at)
                return {"action": "end", "rationale": "recipient opted out; future outreach suppressed"}
            if conversation.status == STATUS_ENDED or self.engagements.is_opted_out(merchant_id, customer_id):
                self._close(conversation, received_at)
                return {"action": "end", "rationale": "conversation closed or recipient opted out"}
            if turn_number >= MAX_TURNS or conversation.meta.get("inbound_count", 0) >= MAX_TURNS - 1:
                self._close(conversation, received_at)
                return {"action": "end", "rationale": "turn budget reached"}
            if conversation.meta.get("composing"):
                return {"action": "wait", "wait_seconds": 1, "rationale": "previous reply is being composed"}
            conversation.meta["inbound_count"] = conversation.meta.get("inbound_count", 0) + 1
            self.conversations.record_inbound(conversation, from_role, message, received_at)
            recipient_key = merchant_id if not customer_id else f"customer:{merchant_id}:{customer_id}"
            _, times_seen = self.engagements.record_inbound(recipient_key, message)
            intent = classify_intent(message, times_seen, conversation)
            streak = self.engagements.bump_auto_reply(recipient_key) if intent == "auto_reply" else 0
            if not streak:
                self.engagements.reset_auto_reply(recipient_key)
            if intent == "objection":
                conversation.meta["objection_count"] = conversation.meta.get("objection_count", 0) + 1
            trigger = self.contexts.trigger(conversation.trigger_id) if conversation.trigger_id else None
            merchant = self.contexts.merchant(merchant_id)
            category = self.contexts.category_for_merchant(merchant_id)
            customer = self.contexts.customer(customer_id) if customer_id else None
            if customer_id and (not customer or customer.get("merchant_id") != merchant_id or
                    not consent_allows(customer, (trigger or {}).get("kind", conversation.meta.get("kind", "")))):
                self._close(conversation, received_at)
                return {"action": "end", "rationale": "customer context or consent no longer permits this conversation"}
            facts = gather_facts(trigger, merchant or {}, category, customer, conversation.meta.get("kind", "")) if trigger else []
            if trigger:
                conversation.meta["kind"] = trigger.get("kind", "")
            # All network work uses an isolated snapshot, never mutable store objects.
            snapshot = deepcopy(conversation)
            conversation.meta["composing"] = True
            revision = self.revision()
        try:
            if intent == "delay":
                raw = {"action": "wait", "wait_seconds": wait_seconds_for(message), "rationale": "recipient asked to reconnect later"}
            else:
                raw = self.composer.compose_reply(intent, snapshot, trigger, merchant, category, customer, facts,
                    auto_reply_streak=streak, incoming_message=message, deadline=deadline)
            response = sanitize_reply(raw)
        except Exception:
            response = {"action": "wait", "wait_seconds": 60, "rationale": "unable to compose safely; backing off"}
        with self.lock:
            conversation.meta.pop("composing", None)
            if self.conversations.get(conversation_id) is not conversation or conversation.status == STATUS_ENDED or self.engagements.is_opted_out(merchant_id, customer_id):
                return {"action": "end", "rationale": "conversation no longer active"}
            if revision != self.revision():
                response = {"action": "wait", "wait_seconds": 1, "rationale": "context changed during composition; awaiting a fresh turn"}
            if response.get("action") == "send":
                body = response["body"]
                if not safe_public_text(body, category) or body in conversation.bot_bodies:
                    response = {"action": "wait", "wait_seconds": 3600, "rationale": "avoiding an unsafe or repeated message"}
            self.conversations.record_outbound(conversation, response, received_at)
            return response

    def _close(self, conversation: Conversation, timestamp: str) -> None:
        conversation.status = STATUS_ENDED
        conversation.updated_at = timestamp
