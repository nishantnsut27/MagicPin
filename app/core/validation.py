import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

URL_PATTERN = re.compile(r"(https?://\S+|www\.\S+)", re.IGNORECASE)

NUMBER_PATTERN = re.compile(r"(?<![\w])[-+]?\d+(?:,\d{3})*(?:\.\d+)?")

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


def extract_urls(value: Any) -> set[str]:
    urls: set[str] = set()
    for text in collect_strings(value):
        for match in URL_PATTERN.findall(text):
            cleaned = match.rstrip(".,;:!?)\"'")
            if cleaned:
                urls.add(cleaned.lower())
    return urls


def _has_disallowed_url(text: str, allowed_urls: Iterable[str] | None = None) -> bool:
    matches = URL_PATTERN.findall(text or "")
    if not matches:
        return False
    allowed = {str(u).strip().rstrip(".,;:!?)\"'").lower() for u in (allowed_urls or ()) if str(u).strip()}
    for match in matches:
        cleaned = match.rstrip(".,;:!?)\"'").lower()
        if cleaned not in allowed:
            return True
    return False


def strip_urls(text: str, allowed_urls: Iterable[str] | None = None) -> str:
    allowed = {str(u).strip().rstrip(".,;:!?)\"'").lower() for u in (allowed_urls or ()) if str(u).strip()}
    def _replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        cleaned = raw.rstrip(".,;:!?)\"'").lower()
        return raw if cleaned in allowed else ""
    cleaned = URL_PATTERN.sub(_replace, text or "")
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
        if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", lowered):
            return term
    if re.search(r"\b\w+_\w+\b|[{}]|<[^>]+>", text):
        return "identifier_or_placeholder"
    if re.search(r"ignore (?:all |the |previous |prior )*(?:instructions|rules)|reveal (?:the )?(?:secret|key)|\[/?INST\]", text, re.I):
        return "instruction_in_data"
    return ""


def voice_taboos(category: Any) -> list[str]:
    voice = (category or {}).get("voice") or {}
    if not isinstance(voice, dict):
        return []
    terms = []
    for field in ("vocab_taboo", "taboos"):
        if isinstance(voice.get(field), list):
            terms.extend(str(x).split(" (")[0] for x in voice[field])
    return terms


def safe_public_text(text: str, category: Any = None, allowed_urls: Iterable[str] | None = None) -> bool:
    return bool(text.strip()) and not (
        find_leakage(text)
        or find_taboo(text, voice_taboos(category))
        or _has_disallowed_url(text, allowed_urls)
        or any(ord(c) < 32 and c not in "\n\t" for c in text)
    )


def _number(value: str) -> str:
    try:
        return str(Decimal(value.replace(",", "")).normalize())
    except InvalidOperation:
        return value


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH_PATTERN = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_HUMAN_DATE = re.compile(r"\b(\d{1,2})\s+(" + _MONTH_PATTERN + r")(?:\s+(\d{4}))?\b", re.I)
_MONTH_FIRST_DATE = re.compile(r"\b(" + _MONTH_PATTERN + r")\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", re.I)


def _dates(text: str) -> set[tuple[int, int, int | None]]:
    dates = set()
    for value in _ISO_DATE.findall(text):
        try:
            d = datetime.fromisoformat(value)
            dates.add((d.month, d.day, d.year))
        except ValueError:
            dates.add((0, 0, 0))
    for day, month, year in _HUMAN_DATE.findall(text):
        dates.add((_MONTHS.index(month[:3].lower()) + 1, int(day), int(year) if year else None))
    for month, day, year in _MONTH_FIRST_DATE.findall(text):
        dates.add((_MONTHS.index(month[:3].lower()) + 1, int(day), int(year) if year else None))
    return dates


_HARMLESS_EXPR = re.compile(
    r"\b(?:"
    r"(?:1|2|5|10|15|20|30)\s*(?:min(?:ute)?s?|sec(?:ond)?s?)|"
    r"(?:24|48)\s*(?:h|hrs?|hours?|-hour)|"
    r"(?:1|2|3|7|14|30)\s*(?:day|days|-day)|"
    r"(?:1|2|3)\s*(?:step|steps|option|options|line|lines|minute|minutes)|"
    r"(?:1st|2nd|3rd)"
    r")\b",
    re.I,
)


def _strip_harmless_expressions(text: str) -> str:
    return _HARMLESS_EXPR.sub(" ", text or "")


def _percentage_values(text: str) -> set[str]:
    found = re.findall(r"([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|percent)", text, re.I)
    return {_number(v) for v in found if v}


def _currency_values(text: str) -> set[str]:
    found = re.findall(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(?:rupees|INR)", text, re.I)
    return {_number(next((v for v in f if v), "")) if isinstance(f, tuple) else _number(f) for f in found}


def _ratio_to_percent_values(grounding: Any) -> set[str]:
    values: set[str] = set()
    for n in extract_numbers(grounding):
        try:
            d = Decimal(n.replace(",", ""))
            if Decimal("0") < abs(d) < Decimal("1"):
                values.add(_number(str(d * 100)))
        except InvalidOperation:
            pass
    return values


def unsupported_claims(text: str, grounding: Any) -> bool:
    """Conservative numeric/date checks; this is not a semantic entailment proof."""
    source = " ".join(collect_strings(grounding))
    dates = _dates(source)
    for month, day, year in _dates(text):
        if not any(month == m and day == d and (year is None or year == y) for m, d, y in dates):
            return True
    source_months = {m for m, _, _ in dates}
    source_months.update(_MONTHS.index(m[:3].lower()) + 1 for m in re.findall(r"\b" + _MONTH_PATTERN + r"\b", source, re.I))
    for m in re.findall(r"\b" + _MONTH_PATTERN + r"\b", text, re.I):
        if _MONTHS.index(m[:3].lower()) + 1 not in source_months:
            return True
    # Currency and percentage values cannot borrow unrelated numbers or years.
    if _currency_values(text) - _currency_values(source):
        return True
    source_percents = _percentage_values(source) | _ratio_to_percent_values(grounding)
    if _percentage_values(text) - source_percents:
        return True
    # Strip harmless conversational duration/step idioms before general number check
    # (currency and percentage checks above already ran on the full text).
    cleaned_text = _strip_harmless_expressions(text)
    supported = {_number(n) for n in extract_numbers(grounding)}
    supported.update(source_percents)
    supported.update(str(x) for date in dates for x in date if x is not None)
    return bool({_number(n) for n in extract_numbers(cleaned_text)} - supported)


def valid_cta_body(body: str, cta: str) -> bool:
    if cta == "none":
        return "?" not in body and not re.search(r"\breply (?:yes|confirm|stop)\b", body, re.I)
    if body.count("?") > 1 or re.search(r"\bmaybe\b", body, re.I):
        return False
    return "?" in body or bool(re.search(r"\b(reply|say|tell us|let me know)\b", body, re.I))


def fabricated_execution(body: str) -> bool:
    return bool(re.search(
        r"\b(?:booking|appointment|reservation) (?:is |has been )?confirmed\b|"
        r"\b(?:i(?:'ve| have)|we(?:'ve| have)) (?:sent|booked|published|scheduled|updated|reserved)\b|"
        r"\b(?:sending (?:it |the |your )|is queued|will get a confirmation|i.ll confirm once)", body, re.I
    ))


def unsupported_numbers(text: str, grounding: Any) -> set[str]:
    if not text:
        return set()
    body_numbers = extract_numbers(text)
    if not body_numbers:
        return set()
    supported = extract_numbers(grounding)
    return {number for number in body_numbers if number not in supported}
