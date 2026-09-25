import re
from typing import Any, Optional

from app.core.composer import FallbackComposer
from app.core.trigger_engine import gather_facts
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
        re.search(rf"(?<!\w){re.escape(pattern)}(?!\w)", normalized) is not None
        for pattern in COMMITMENT_PATTERNS
    )


def classify_intent(
    message: str,
    times_seen: int,
    conversation: Conversation,
) -> str:
    normalized = normalize_message(message)
    if any(pattern in normalized for pattern in OPT_OUT_PATTERNS):
        return "opt_out"
    canned = any(pattern in normalized for pattern in CANNED_PATTERNS)
    if canned or times_seen >= 3:
        return "auto_reply"
    if _commitment_match(normalized):
        return "commitment"
    if any(pattern in normalized for pattern, _seconds in DELAY_PATTERNS):
        return "delay"
    if any(pattern in normalized for pattern in OBJECTION_PATTERNS):
        return "objection"
    if any(pattern in normalized for pattern in REJECT_HARD_PATTERNS):
        return "reject_hard"
    if QUESTION_PATTERN.search(normalized):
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
    ) -> None:
        self.contexts = context_store
        self.conversations = conversation_store
        self.engagements = engagement_store
        self.composer = composer or FallbackComposer()

    def handle(self, conversation_id: str, merchant_id: Optional[str], customer_id: Optional[str], from_role: str, message: str, received_at: str, turn_number: int) -> dict[str, Any]:
        conversation, _created = self.conversations.get_or_create(
            conversation_id,
            merchant_id,
            customer_id,
            None,
            "vera" if from_role == "merchant" else "merchant_on_behalf",
            received_at,
        )
        if conversation.merchant_id and not merchant_id:
            merchant_id = conversation.merchant_id
        if conversation.customer_id and not customer_id:
            customer_id = conversation.customer_id
        self.conversations.record_inbound(conversation, from_role, message, received_at)
        if conversation.status == STATUS_ENDED:
            return {"action": "end", "rationale": "conversation already closed; no further messages"}
        if merchant_id and self.engagements.is_opted_out(merchant_id, customer_id):
            self._close(conversation, received_at)
            return {"action": "end", "rationale": "messaging suppressed for this recipient; ending conversation"}
        if turn_number >= MAX_TURNS:
            self._close(conversation, received_at)
            return {"action": "end", "rationale": "turn budget reached; ending conversation"}

        normalized, times_seen = self.engagements.record_inbound(merchant_id or "unknown", message)
        intent = classify_intent(message, times_seen, conversation)

        if intent == "opt_out":
            if from_role == "customer" and customer_id:
                self.engagements.opt_out_customer(customer_id)
            elif merchant_id:
                self.engagements.opt_out_merchant(merchant_id)
            self._close(conversation, received_at)
            response = self.composer.compose_reply("opt_out", conversation, None, None, None, None, [])
            self.conversations.record_outbound(conversation, response, received_at)
            return response

        if intent == "auto_reply":
            streak = self.engagements.bump_auto_reply(merchant_id or "unknown")
        else:
            streak = 0
            self.engagements.reset_auto_reply(merchant_id or "unknown")

        trigger = self.contexts.trigger(conversation.trigger_id) if conversation.trigger_id else None
        merchant = self.contexts.merchant(conversation.merchant_id) if conversation.merchant_id else None
        category = self.contexts.category_for_merchant(conversation.merchant_id) if conversation.merchant_id else None
        customer = self.contexts.customer(conversation.customer_id) if conversation.customer_id else None
        facts = gather_facts(trigger, merchant or {}, category, customer, conversation.meta.get("kind", "")) if trigger else []

        if intent == "delay":
            response = {
                "action": "wait",
                "wait_seconds": wait_seconds_for(message),
                "rationale": "merchant asked to reconnect later; waiting for the requested window",
            }
        else:
            if intent == "objection":
                conversation.meta["objection_count"] = int(conversation.meta.get("objection_count", 0)) + 1
            response = self.composer.compose_reply(
                intent,
                conversation,
                trigger,
                merchant,
                category,
                customer,
                facts,
                auto_reply_streak=streak,
                incoming_message=message,
            )

        self._validate_response_shape(response)
        self.conversations.record_outbound(conversation, response, received_at)
        if conversation.meta.get("kind") and intent == "commitment" and merchant_id:
            self.engagements.record_send(
                merchant_id,
                conversation.meta.get("suppression_key"),
                conversation.trigger_id,
                response.get("body", ""),
            )
        return response

    def _close(self, conversation: Conversation, timestamp: str) -> None:
        conversation.status = STATUS_ENDED
        conversation.updated_at = timestamp

    def _validate_response_shape(self, response: dict[str, Any]) -> None:
        action = response.get("action")
        if action not in ("send", "wait", "end"):
            response.clear()
            response.update({"action": "end", "rationale": "invalid action; ending safely"})
        elif action == "send" and not str(response.get("body", "")).strip():
            response.clear()
            response.update({"action": "wait", "wait_seconds": 3600, "rationale": "empty body; backing off"})
