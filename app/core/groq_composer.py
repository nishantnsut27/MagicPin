import hashlib
import json
from typing import Any, Optional

MAX_BRIEF_CACHE_KEYS = 200

from app.core.brief import (
    build_proactive_brief,
    build_reply_brief,
    grounding_universe,
    serialize_brief,
)
from app.core.composer import FallbackComposer
from app.core.trigger_engine import Decision
from app.core.validation import (
    MAX_GROQ_BODY_CHARS,
    find_leakage,
    find_taboo,
    strip_urls,
    unsupported_numbers,
)

SYSTEM_PROMPT = (
    "ROLE: You are the language-realization component of Vera, an engagement assistant.\n"
    "CORE RULE: Generate only from the supplied grounded context.\n"
    "NEVER: invent facts, metrics, prices, dates, offers, sources, customer history, "
    "research findings, or regulatory claims. Never expose internal reasoning, implementation "
    "details, system terms, or any mention of prompts, models, judges, or simulators.\n"
    "NEVER include raw identifiers in the message: no item or digest IDs (d_2026...), no "
    "template or payload field names, no enum values like postcard_or_phone_call — express "
    "every fact in natural language.\n"
    "STYLE: Follow the supplied category voice exactly: tone, register, salutation, allowed "
    "vocabulary, code-mixing. Avoid every taboo term.\n"
    "OBJECTIVE: Produce one useful, natural, specific message that follows the supplied "
    "engagement strategy and CTA. Concise. One CTA maximum. No URLs.\n"
    "OUTPUT: Return ONLY a JSON object: {\"body\": \"<the message>\", \"rationale\": \"<one "
    "short observable sentence describing what the message does>\"}."
)

GENERATE_REPLY_INTENTS = {"commitment", "question", "objection", "continue"}


class GroqComposer:
    def __init__(self, client: Any, fallback: Optional[FallbackComposer] = None) -> None:
        self.client = client
        self.fallback = fallback or FallbackComposer()
        self._brief_cache: dict[str, dict[str, str]] = {}

    def _brief_key(self, brief: dict[str, Any]) -> str:
        return hashlib.sha256(serialize_brief(brief).encode("utf-8")).hexdigest()

    def compose_proactive(self, decision: Decision, conversation_id: str, now_iso: str) -> dict[str, Any]:
        envelope = self.fallback.compose_proactive(decision, conversation_id, now_iso)
        brief = build_proactive_brief(decision, conversation_id, now_iso)
        candidate = self._generate(brief)
        if candidate is None:
            return envelope
        envelope["body"] = candidate["body"]
        envelope["rationale"] = candidate["rationale"]
        return envelope

    def compose_reply(
        self,
        intent: str,
        conversation: Any,
        trigger: Optional[dict[str, Any]],
        merchant: Optional[dict[str, Any]],
        category: Optional[dict[str, Any]],
        customer: Optional[dict[str, Any]],
        facts: list[dict[str, str]],
        auto_reply_streak: int = 0,
        incoming_message: str = "",
    ) -> dict[str, Any]:
        if intent == "auto_reply" and auto_reply_streak >= 2:
            return self.fallback.compose_reply(
                intent, conversation, trigger, merchant, category, customer, facts, auto_reply_streak
            )
        envelope = self.fallback.compose_reply(
            intent, conversation, trigger, merchant, category, customer, facts, auto_reply_streak
        )
        if envelope.get("action") != "send":
            return envelope
        if intent not in GENERATE_REPLY_INTENTS and intent != "auto_reply":
            return envelope
        brief = build_reply_brief(
            intent, conversation, trigger, merchant, category, customer,
            facts, incoming_message, auto_reply_streak,
        )
        candidate = self._generate(brief)
        if candidate is None:
            return envelope
        envelope["body"] = candidate["body"]
        envelope["rationale"] = candidate["rationale"]
        return envelope

    def _generate(self, brief: dict[str, Any]) -> Optional[dict[str, str]]:
        key = self._brief_key(brief)
        cached = self._brief_cache.get(key)
        if cached is not None:
            return cached
        try:
            result = self.client.complete_json(SYSTEM_PROMPT, serialize_brief(brief), temperature=0.0)
        except Exception:
            return None
        checked = self._check(result, brief)
        if checked is not None:
            if len(self._brief_cache) >= MAX_BRIEF_CACHE_KEYS:
                self._brief_cache.clear()
            self._brief_cache[key] = checked
        return checked

    def _check(self, result: Any, brief: dict[str, Any]) -> Optional[dict[str, str]]:
        if not isinstance(result, dict):
            return None
        body = result.get("body")
        if not isinstance(body, str):
            return None
        body = strip_urls(body).strip()
        if len(body) < 2 or len(body) > MAX_GROQ_BODY_CHARS:
            return None
        rationale = result.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            rationale = "Grounded message realized from the supplied context."
        rationale = rationale.strip()[:300]
        if find_leakage(body) or find_leakage(rationale):
            return None
        voice = (brief.get("category") or {}).get("voice") or {}
        taboo_terms = voice.get("vocab_taboo") or []
        if taboo_terms and find_taboo(body, taboo_terms):
            return None
        bad_numbers = unsupported_numbers(body, grounding_universe(brief))
        if bad_numbers:
            return None
        return {"body": body, "rationale": rationale}


def parse_candidate_payload(raw: str) -> Any:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
