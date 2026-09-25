import re
from typing import Any, Iterable

URL_PATTERN = re.compile(r"(https?://\S+|www\.\S+)", re.IGNORECASE)

NUMBER_PATTERN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")

KNOWN_CTAS = {"open_ended", "binary_yes_no", "binary_confirm_cancel", "multi_choice_slot", "none"}

REQUIRED_ACTION_FIELDS = ("conversation_id", "merchant_id", "send_as", "body", "cta", "rationale")

LEAKAGE_TERMS = (
    "judge",
    "simulator",
    "groq",
    "llm",
    "prompt",
    "api key",
    "system message",
    "system prompt",
    "chat completion",
    "structured output",
    "json",
    "suppression_key",
    "suppression key",
    "context store",
    "backend",
)

MAX_GROQ_BODY_CHARS = 600


def strip_urls(text: str) -> str:
    cleaned = URL_PATTERN.sub("", text or "")
    return re.sub(r"\s{2,}", " ", cleaned).replace(" ,", ",").strip(" ,")


def sanitize_action_dict(action: dict[str, Any]) -> dict[str, Any] | None:
    for field in REQUIRED_ACTION_FIELDS:
        if not str(action.get(field) or "").strip():
            return None
    body = strip_urls(str(action.get("body", "")))
    if not body:
        return None
    action["body"] = body
    if action.get("cta") not in KNOWN_CTAS:
        action["cta"] = "open_ended"
    return action


def sanitize_tick_actions(actions: list[dict[str, Any]], max_actions: int) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    seen_conversations: set[str] = set()
    for action in actions:
        if len(sanitized) >= max_actions:
            break
        conversation_id = str(action.get("conversation_id") or "")
        if not conversation_id or conversation_id in seen_conversations:
            continue
        clean = sanitize_action_dict(action)
        if clean is None:
            continue
        seen_conversations.add(conversation_id)
        sanitized.append(clean)
    return sanitized


def sanitize_reply(response: dict[str, Any]) -> dict[str, Any]:
    action = response.get("action")
    if action == "send":
        body = strip_urls(str(response.get("body", "")))
        cta = response.get("cta") if response.get("cta") in KNOWN_CTAS else "open_ended"
        if not body:
            return {
                "action": "wait",
                "wait_seconds": 3600,
                "rationale": "composed body failed validation; backing off instead of sending malformed text",
            }
        return {"action": "send", "body": body, "cta": cta, "rationale": str(response.get("rationale", ""))}
    if action == "wait":
        try:
            seconds = int(response.get("wait_seconds", 3600))
        except (TypeError, ValueError):
            seconds = 3600
        return {"action": "wait", "wait_seconds": max(1, seconds), "rationale": str(response.get("rationale", ""))}
    if action == "end":
        return {"action": "end", "rationale": str(response.get("rationale", ""))}
    return {"action": "end", "rationale": "unknown action; ending safely"}


def collect_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from collect_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from collect_strings(item)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def extract_numbers(value: Any) -> set[str]:
    numbers: set[str] = set()
    for text in collect_strings(value):
        for match in NUMBER_PATTERN.findall(text):
            numbers.add(match.replace(",", "").rstrip("."))
    numbers.discard("")
    return numbers


def find_taboo(text: str, taboo_terms: Iterable[str]) -> str:
    lowered = (text or "").lower()
    for term in taboo_terms:
        candidate = str(term).strip().lower()
        if candidate and candidate in lowered:
            return str(term)
    return ""


def find_leakage(text: str) -> str:
    lowered = (text or "").lower()
    for term in LEAKAGE_TERMS:
        if term in lowered:
            return term
    return ""


def unsupported_numbers(text: str, grounding: Any) -> set[str]:
    if not text:
        return set()
    body_numbers = extract_numbers(text)
    if not body_numbers:
        return set()
    supported = extract_numbers(grounding)
    return {number for number in body_numbers if number not in supported}
