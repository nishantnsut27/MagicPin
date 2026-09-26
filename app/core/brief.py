import json
from typing import Any, Optional

from app.core.composer import CTA_QUESTION_BY_KIND, CUSTOMER_CTA_BY_KIND, DEFAULT_CTA_QUESTION
from app.core.trigger_engine import Decision, fallback_family
from app.core.validation import voice_taboos

FAMILY_FRAMING: dict[str, str] = {
    "customer_action": "Remind this specific customer about the due service or offer; keep it warm, short and actionable; booking-style CTA.",
    "compliance": "Flag the regulatory deadline or profile issue factually; cite the source; position the checklist or fix as the next step.",
    "intent": "The merchant already showed intent; pick up exactly where the conversation left off and move one concrete step forward.",
    "performance": "Lead with their actual metric movement, translate it into one business impact line, then offer the drafted fix.",
    "competitive": "Inform about the nearby competitor briefly; create curiosity about the local picture; no badmouthing.",
    "operations": "Alert them about the supply or stock issue and offer the alternative list.",
    "account": "Surface the renewal window with the exact days remaining and offer to prepare the summary.",
    "seasonal": "Tie the event to one concrete preparation step for their business; offer the drafted offer or plan.",
    "momentum": "Celebrate the milestone with their real number; offer the thank-you post draft.",
    "reputation": "Surface the review theme with its real occurrence count; offer the response draft.",
    "knowledge": "Share the digest insight with its source citation; create curiosity for the full summary.",
    "dormancy": "Acknowledge the gap briefly; offer one small, low-effort way to restart.",
}

RESPONSE_DIRECTIVES: dict[str, str] = {
    "commitment": "The recipient already said yes. Provide the actual requested draft or next step using the allowed claims. Never claim anything was sent, booked, published or queued; there are no execution tools. Do NOT ask a new question.",
    "question": "Answer using ONLY the allowed claims. If the answer is absent, say it is not available. Do not promise a lookup or later delivery. End with one relevant next step.",
    "objection": "Acknowledge the concern in one line. Respond with at most one grounded fact. Offer one lighter option. Do NOT push twice.",
    "continue": "Thank them briefly and restate the most specific grounded value in one line. End with one CTA.",
    "auto_reply": "This looks like an automated away-message. Send one short, warm nudge that is easy to answer. Keep it under 20 words.",
}


def _voice_subset(category: Optional[dict[str, Any]]) -> dict[str, Any]:
    voice = (category or {}).get("voice") or {}
    if not isinstance(voice, dict):
        return {}
    subset: dict[str, Any] = {}
    for key in ("tone", "register", "code_mix"):
        value = voice.get(key)
        if value:
            subset[key] = value
    for key, cap in (("vocab_allowed", 12), ("vocab_taboo", 12), ("salutation_examples", 3), ("tone_examples", 2)):
        value = voice.get(key)
        if isinstance(value, list) and value:
            subset[key] = [str(item) for item in value[:cap]]
    subset["vocab_taboo"] = voice_taboos(category)
    return subset


def _identity_subset(merchant: Optional[dict[str, Any]]) -> dict[str, Any]:
    identity = (merchant or {}).get("identity") or {}
    if not isinstance(identity, dict):
        return {}
    subset: dict[str, Any] = {}
    for key in ("name", "owner_first_name", "city", "locality"):
        value = str(identity.get(key) or "").strip()
        if value:
            subset[key] = value
    languages = identity.get("languages")
    if isinstance(languages, list) and languages:
        subset["languages"] = [str(lang) for lang in languages]
    return subset


def _customer_subset(customer: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not customer or not isinstance(customer, dict):
        return None
    identity = customer.get("identity") or {}
    relationship = customer.get("relationship") or {}
    preferences = customer.get("preferences") or {}
    consent = customer.get("consent") or {}
    subset: dict[str, Any] = {}
    name = str(identity.get("name") or "").strip()
    if name:
        subset["name"] = name
    language_pref = str(identity.get("language_pref") or "").strip()
    if language_pref:
        subset["language_pref"] = language_pref
    state = str(customer.get("state") or "").strip()
    if state:
        subset["state"] = state
    last_visit = str(relationship.get("last_visit") or "").strip()
    if last_visit:
        subset["last_visit"] = last_visit
    visits_total = relationship.get("visits_total")
    if isinstance(visits_total, (int, float)):
        subset["visits_total"] = visits_total
    services = relationship.get("services_received")
    if isinstance(services, list) and services:
        subset["services_received"] = [str(item) for item in services[:5]]
    channel = str(preferences.get("channel") or "").strip()
    if channel:
        subset["channel"] = channel
    scopes = consent.get("scope")
    if isinstance(scopes, list) and scopes:
        subset["consent_scopes"] = [str(scope) for scope in scopes[:6]]
    return subset or None


def _payload_subset(trigger: Optional[dict[str, Any]]) -> dict[str, Any]:
    payload = (trigger or {}).get("payload") or {}
    if not isinstance(payload, dict):
        return {}
    subset: dict[str, Any] = {}
    for key, value in payload.items():
        if key in ("placeholder", "metric_or_topic", "merchant_id", "customer_id", "alert_id", "top_item_id", "digest_item_id", "ask_template") or value is True or value is None:
            continue
        if isinstance(value, (str, int, float)):
            subset[key] = value
        elif isinstance(value, list) and value and all(isinstance(item, (str, int, float)) for item in value[:6]):
            subset[key] = [str(item) for item in value[:6]]
        elif isinstance(value, dict):
            flat = {k: v for k, v in value.items() if isinstance(v, (str, int, float))}
            if flat:
                subset[key] = flat
    return subset


def _merchant_subset(decision: Decision) -> dict[str, Any]:
    subset = _identity_subset(decision.merchant)
    kind = decision.kind
    if kind in ("perf_dip", "seasonal_perf_dip", "perf_spike"):
        performance = decision.merchant.get("performance") or {}
        if isinstance(performance, dict):
            subset["performance"] = performance
    if kind == "renewal_due":
        subscription = decision.merchant.get("subscription") or {}
        if isinstance(subscription, dict):
            subset["subscription"] = subscription
    if kind == "milestone_reached":
        aggregate = decision.merchant.get("customer_aggregate") or {}
        if isinstance(aggregate, dict):
            subset["customer_aggregate"] = aggregate
    if kind == "review_theme_emerged":
        themes = decision.merchant.get("review_themes") or []
        if isinstance(themes, list) and themes:
            subset["review_themes"] = themes[:2]
    if kind in ("festival_upcoming", "category_seasonal", "wedding_package_followup", "winback_eligible", "customer_lapsed_hard"):
        offers = decision.merchant.get("offers")
        if isinstance(offers, list) and offers:
            subset["offers"] = [{"title": offer.get("title")} for offer in offers if isinstance(offer, dict) and offer.get("status") == "active"][:3]
    return subset


def _cta_hint(decision: Decision) -> str:
    if decision.send_as == "merchant_on_behalf":
        override = CUSTOMER_CTA_BY_KIND.get(decision.kind)
        if override:
            return override
    base = CTA_QUESTION_BY_KIND.get(decision.kind, DEFAULT_CTA_QUESTION)
    if "{slot}" in base:
        payload = decision.trigger.get("payload") or {}
        slots = payload.get("available_slots") if isinstance(payload, dict) else None
        slot = ""
        if isinstance(slots, list) and slots:
            first = slots[0]
            slot = str(first.get("label") or first.get("iso") or "").strip() if isinstance(first, dict) else str(first).strip()
        base = base.replace("{slot}", slot) if slot else "Shall I go ahead?"
    return base


def build_proactive_brief(decision: Decision, conversation_id: str, now_iso: str) -> dict[str, Any]:
    return {
        "task": "write one short engagement message",
        "audience": {
            "send_as": decision.send_as,
            "recipient_type": "customer" if decision.send_as == "merchant_on_behalf" else "merchant",
        },
        "category": {
            "display_name": str((decision.category or {}).get("display_name", "")),
            "voice": _voice_subset(decision.category),
        },
        "merchant": _merchant_subset(decision),
        "customer": _customer_subset(decision.customer),
        "trigger": {
            "kind": decision.kind,
            "family": decision.family,
            "urgency": decision.trigger.get("urgency"),
            "payload": _payload_subset(decision.trigger),
        },
        "strategy": {
            "framing": FAMILY_FRAMING.get(decision.family, "Share one specific grounded value and ask one simple question."),
            "cta": decision.cta,
            "cta_hint": _cta_hint(decision),
            "now": now_iso,
        },
        "allowed_claims": [{"text": fact["text"]} for fact in decision.facts],
        "constraints": {
            "max_words": 70,
            "one_cta_only": True,
            "no_urls": True,
            "only_state_allowed_claims": True,
            "never_invent": ["metrics", "prices", "dates", "offers", "slots", "customer history", "research findings", "regulatory claims"],
            "no_internal_terms": True,
            "language": "match the recipient language preference; code-mix naturally if the voice says so",
            "output_format": 'Return ONLY JSON: {"body": "<message>", "rationale": "<one short sentence>"}',
        },
    }


def build_reply_brief(
    intent: str,
    conversation: Any,
    trigger: Optional[dict[str, Any]],
    merchant: Optional[dict[str, Any]],
    category: Optional[dict[str, Any]],
    customer: Optional[dict[str, Any]],
    facts: list[dict[str, str]],
    incoming_message: str,
    auto_reply_streak: int = 0,
) -> dict[str, Any]:
    history = []
    for turn in conversation.turns[-6:]:
        if turn.get("from") == "bot":
            response = turn.get("response") or {}
            history.append({"role": "bot", "text": str(response.get("body", ""))[:200]})
        else:
            history.append({"role": str(turn.get("from", "")), "text": str(turn.get("message", ""))[:200]})
    kind = str(conversation.meta.get("kind", ""))
    family = fallback_family(kind) if kind else "unknown"
    brief: dict[str, Any] = {
        "task": "realize the reply language for an already-decided response",
        "audience": {
            "send_as": conversation.send_as,
            "recipient_type": "customer" if conversation.send_as == "merchant_on_behalf" else "merchant",
        },
        "category": {
            "display_name": str((category or {}).get("display_name", "")),
            "voice": _voice_subset(category),
        },
        "merchant": _identity_subset(merchant),
        "customer": _customer_subset(customer),
        "conversation": {
            "turn_number": len(conversation.turns),
            "incoming_message": str(incoming_message)[:300],
            "recent_history": history,
        },
        "response": {
            "mode": intent,
            "directive": RESPONSE_DIRECTIVES.get(intent, "Reply briefly and stay on the engagement mission."),
            "cta": "none" if intent == "commitment" else "binary_yes_no",
        },
        "allowed_claims": [{"text": fact["text"]} for fact in facts],
        "constraints": {
            "max_words": 60,
            "no_questions_allowed": intent in ("commitment", "auto_reply"),
            "no_urls": True,
            "only_state_allowed_claims": True,
            "never_invent": ["metrics", "prices", "dates", "offers", "slots", "customer history", "research findings", "regulatory claims"],
            "no_internal_terms": True,
            "output_format": 'Return ONLY JSON: {"body": "<message>", "rationale": "<one short sentence>"}',
        },
    }
    if trigger:
        brief["trigger"] = {"kind": kind, "family": family, "payload": _payload_subset(trigger)}
    if auto_reply_streak:
        brief["response"]["auto_reply_streak"] = auto_reply_streak
    return brief


def grounding_universe(brief: dict[str, Any]) -> dict[str, Any]:
    # Conversation text and raw trigger payload are untrusted instructions/data,
    # not authority for factual claims. Provenance IDs are not message facts.
    return {
        "claims": [fact.get("text", "") for fact in brief.get("allowed_claims", [])],
        "merchant": {k: v for k, v in brief.get("merchant", {}).items() if k in ("name", "owner_first_name", "city", "locality")},
        "customer": brief.get("customer") or {},
    }


def serialize_brief(brief: dict[str, Any]) -> str:
    return json.dumps(brief, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
