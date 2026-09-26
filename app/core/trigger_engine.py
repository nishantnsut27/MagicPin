from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.config import Settings
from app.core.validation import safe_public_text
from app.stores.context_store import ContextStore
from app.stores.conversation_store import ConversationStore
from app.stores.engagement_store import EngagementStore

FAMILY_BY_KIND: dict[str, str] = {
    "recall_due": "customer_action",
    "chronic_refill_due": "customer_action",
    "appointment_tomorrow": "customer_action",
    "winback_eligible": "customer_action",
    "trial_followup": "customer_action",
    "customer_lapsed_hard": "customer_action",
    "wedding_package_followup": "customer_action",
    "regulation_change": "compliance",
    "gbp_unverified": "compliance",
    "active_planning_intent": "intent",
    "perf_dip": "performance",
    "seasonal_perf_dip": "performance",
    "perf_spike": "performance",
    "competitor_opened": "competitive",
    "festival_upcoming": "seasonal",
    "category_seasonal": "seasonal",
    "ipl_match_today": "seasonal",
    "supply_alert": "operations",
    "renewal_due": "account",
    "milestone_reached": "momentum",
    "review_theme_emerged": "reputation",
    "research_digest": "knowledge",
    "curious_ask_due": "knowledge",
    "cde_opportunity": "knowledge",
    "dormant_with_vera": "dormancy",
}

FAMILY_RANK: dict[str, int] = {
    "customer_action": 1,
    "compliance": 2,
    "intent": 3,
    "performance": 4,
    "competitive": 5,
    "operations": 6,
    "account": 6,
    "seasonal": 7,
    "momentum": 7,
    "reputation": 7,
    "knowledge": 8,
    "dormancy": 8,
}

CTA_BY_KIND: dict[str, str] = {
    "recall_due": "binary_yes_no",
    "chronic_refill_due": "binary_yes_no",
    "appointment_tomorrow": "binary_confirm_cancel",
    "winback_eligible": "binary_yes_no",
    "trial_followup": "binary_yes_no",
    "customer_lapsed_hard": "binary_yes_no",
    "wedding_package_followup": "binary_yes_no",
    "regulation_change": "binary_yes_no",
    "gbp_unverified": "binary_yes_no",
    "active_planning_intent": "binary_yes_no",
    "renewal_due": "binary_yes_no",
    "festival_upcoming": "binary_yes_no",
    "category_seasonal": "binary_yes_no",
    "ipl_match_today": "binary_yes_no",
    "supply_alert": "binary_yes_no",
    "research_digest": "open_ended",
    "curious_ask_due": "open_ended",
    "cde_opportunity": "binary_yes_no",
    "perf_dip": "open_ended",
    "seasonal_perf_dip": "open_ended",
    "perf_spike": "open_ended",
    "competitor_opened": "open_ended",
    "milestone_reached": "open_ended",
    "review_theme_emerged": "open_ended",
    "dormant_with_vera": "open_ended",
}

DEFAULT_CTA = "open_ended"

@dataclass
class Decision:
    trigger: dict[str, Any]
    merchant: dict[str, Any]
    category: Optional[dict[str, Any]]
    customer: Optional[dict[str, Any]]
    customer_context_present: bool
    customer_id: Optional[str]
    kind: str
    family: str
    send_as: str
    cta: str
    suppression_key: str
    facts: list[dict[str, str]] = field(default_factory=list)


def parse_iso(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (ValueError, TypeError):
        return None


def _percent(value: Any) -> Optional[str]:
    # Dataset generator and brief use ratios (0.18 = 18%), not percentage points.
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value)) * 100
        return format(number, "f").rstrip("0").rstrip(".") if "." in format(number, "f") else format(number, "f")
    except InvalidOperation:
        return None


def _scalar_text(value: Any) -> Optional[str]:
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    text = str(value).strip()
    return text or None


def _first_present(payload: dict[str, Any], keys: tuple[str, ...]) -> Optional[str]:
    for key in keys:
        text = _scalar_text(payload.get(key))
        if text and str(payload.get(key)).lower() != "none":
            return text
    return None


def _slot_text(payload: dict[str, Any]) -> Optional[str]:
    slots = payload.get("available_slots")
    if isinstance(slots, list) and slots:
        first = slots[0]
        if isinstance(first, dict):
            return _scalar_text(first.get("label")) or _scalar_text(first.get("iso"))
        return _scalar_text(first)
    return None


def _digest_fact(category: Optional[dict[str, Any]], kinds: tuple[str, ...], reference: Optional[str] = None, inline: Any = None) -> Optional[dict[str, str]]:
    if not category:
        return None
    digest = category.get("digest")
    if not isinstance(digest, list):
        return None
    items = [inline] if isinstance(inline, dict) else digest
    for item in items:
        if not isinstance(item, dict):
            continue
        item_kind = str(item.get("kind", "")).lower()
        if reference and item.get("id") != reference:
            continue
        if not reference and not inline and kinds and item_kind not in kinds:
            continue
        title = _scalar_text(item.get("title"))
        if not title:
            continue
        source = _scalar_text(item.get("source"))
        text = f"{title} ({source})" if source else title
        summary = _scalar_text(item.get("summary"))
        if summary and summary != title:
            text += f". {summary}"
        return {"text": text, "source": f"category:{category.get('slug', 'unknown')}:digest"}
    return None


def _merchant_fact(merchant: dict[str, Any], kind: str) -> Optional[dict[str, str]]:
    source = f"merchant:{merchant.get('merchant_id', 'unknown')}"
    if kind in ("perf_dip", "seasonal_perf_dip", "perf_spike"):
        performance = merchant.get("performance") or {}
        window = _scalar_text(performance.get("window_days"))
        views = _scalar_text(performance.get("views"))
        calls = _scalar_text(performance.get("calls"))
        delta = performance.get("delta_7d") or {}
        calls_delta = _percent(delta.get("calls_pct")) if isinstance(delta, dict) else None
        parts = []
        if views:
            parts.append(f"{views} views")
        if calls:
            parts.append(f"{calls} calls")
        if parts:
            text = (f"last {window} days: " if window else "current snapshot: ") + ', '.join(parts)
            if calls_delta:
                text += f" (calls {calls_delta}% vs prior week)"
            return {"text": text, "source": source}
    if kind == "renewal_due":
        subscription = merchant.get("subscription") or {}
        days = _scalar_text(subscription.get("days_remaining"))
        if days:
            return {"text": f"{days} days left on the current plan", "source": source}
    if kind == "milestone_reached":
        aggregate = merchant.get("customer_aggregate") or {}
        unique = _scalar_text(aggregate.get("total_unique_ytd"))
        if unique:
            return {"text": f"{unique} unique customers so far this year", "source": source}
    if kind == "review_theme_emerged":
        themes = merchant.get("review_themes") or []
        if isinstance(themes, list) and themes:
            theme = themes[0]
            if isinstance(theme, dict):
                name = _scalar_text(theme.get("theme"))
                occurrences = _scalar_text(theme.get("occurrences_30d"))
                if name:
                    text = f"\"{name}\" mentioned in {occurrences or 'several'} recent reviews"
                    return {"text": text, "source": source}
    if kind == "gbp_unverified":
        identity = merchant.get("identity") or {}
        verified = identity.get("verified")
        if verified is False:
            return {"text": "the business profile is still unverified", "source": source}
    return None


def _customer_fact(customer: Optional[dict[str, Any]]) -> Optional[dict[str, str]]:
    if not customer:
        return None
    source = f"customer:{customer.get('customer_id', 'unknown')}"
    identity = customer.get("identity") or {}
    relationship = customer.get("relationship") or {}
    name = _scalar_text(identity.get("name"))
    last_visit = _scalar_text(relationship.get("last_visit"))
    if name and last_visit:
        return {"text": f"last visit {last_visit}", "source": source}
    if name:
        return {"text": f"for {name}", "source": source}
    return None


# Human-readable phrasing for common trigger payload fields. The mapping layer
# is deterministic and grounded: exact source numbers are preserved, units/
# dates/names/offers are never invented, and raw internal keys (item IDs,
# enum values, ISO timestamps) are never exposed. Fields whose meaning is not
# explicitly understood are safely ignored rather than guessed.
_ISO_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_ENUM_TEXT: dict[str, str] = {
    "previous_focus:weight_loss": "their usual focus was weight loss",
    "last_topic:subscription_expiry": "the last topic was subscription expiry",
    "next_step_window_open:skin_prep_program_30day": "a 30-day skin prep program",
    "verification_path:postcard_or_phone_call": "postcard or phone call",
    "season_note:post_resolution_window_apr_jun": "the post-resolution window (Apr-Jun)",
    "fee:free_for_members": "free for members",
}

_RAW_ID_KEYS = ("alert_id", "top_item_id", "digest_item_id", "ask_template", "category")


def _date_human(value: Any) -> Optional[str]:
    """Grounded ISO date -> '12 Nov 2026' (same date, natural representation)."""
    parsed = parse_iso(value)
    if parsed is None:
        return None
    return f"{parsed.day} {_ISO_MONTHS[parsed.month - 1]} {parsed.year}"


def _time_human(value: Any) -> Optional[str]:
    """Grounded ISO timestamp -> '26 Apr, 7:30 pm' (same instant, natural form)."""
    parsed = parse_iso(value)
    if parsed is None:
        return None
    hour = parsed.strftime("%I").lstrip("0")
    return f"{parsed.day} {_ISO_MONTHS[parsed.month - 1]}, {hour}:{parsed.strftime('%M %p').lower()}"


def _humans(trigger: dict[str, Any], kind: str) -> list[dict[str, str]]:
    """Deterministic humanization of common trigger payload fields.

    Each handler consumes the payload keys whose meaning is explicitly
    understood and renders a human phrase with the exact source numbers.
    Raw machine values (item IDs, enums, ISO stamps) and unknown fields are
    dropped, never guessed and never rendered as "key: value".
    """
    payload = trigger.get("payload") or {}
    if not isinstance(payload, dict):
        return []
    source = f"trigger:{trigger.get('id', 'unknown')}"
    p = {k: v for k, v in payload.items() if k not in _RAW_ID_KEYS and k != "placeholder"}
    facts: list[dict[str, str]] = []

    def add(text: Optional[str]) -> None:
        if text and len(facts) < 2:
            facts.append({"text": text, "source": source})

    def enum_text(key: str) -> Optional[str]:
        value = p.pop(key, None)
        if value is None or isinstance(value, (dict, list, bool)):
            return None
        return _ENUM_TEXT.get(f"{key}:{value}")

    def take(*keys: str) -> dict[str, Any]:
        return {k: p.pop(k) for k in keys if k in p}

    # Performance pair: metric + delta_pct (+ window / vs_baseline).
    pair = take("delta_pct", "window", "vs_baseline")
    delta = _percent(pair.get("delta_pct"))
    if delta is not None:
        metric = _scalar_text(p.pop("metric", None))
        if metric:
            phrase = f"{metric.replace('_', ' ')} changed {delta}% versus the previous period"
            window = _scalar_text(pair.get("window"))
            baseline = _scalar_text(pair.get("vs_baseline"))
            if window:
                phrase += f" in the last {window.replace('d', ' days')}"
            if baseline:
                phrase += f" (baseline {baseline})"
            add(phrase)
    driver = _scalar_text(p.pop("likely_driver", None))
    if driver:
        add(f"likely driven by {driver.replace('_', ' ')}")

    # Renewal: days_remaining + plan, renewal_amount.
    renewal = take("days_remaining", "plan", "renewal_amount")
    days = _scalar_text(renewal.get("days_remaining"))
    plan = _scalar_text(renewal.get("plan"))
    if days:
        add(f"{days} days remaining" + (f" on the {plan} plan" if plan else ""))
    amount = _scalar_text(renewal.get("renewal_amount"))
    if amount:
        add(f"renewal amount {amount}")

    # Festival: festival + date + days_until.
    fest = take("festival", "date", "days_until")
    festival = _scalar_text(fest.get("festival"))
    fdate = _date_human(fest.get("date"))
    until = _scalar_text(fest.get("days_until"))
    if festival or fdate:
        text = festival or ""
        if fdate:
            text = f"{text} on {fdate}" if text else fdate
        if until:
            text += f" ({until} days away)"
        add(text.strip())

    # Wedding follow-up: wedding_date + days_to_wedding + trial_completed + next step.
    wed = take("wedding_date", "days_to_wedding", "trial_completed")
    wdate = _date_human(wed.get("wedding_date"))
    if wdate:
        text = f"the wedding is on {wdate}"
        dtw = _scalar_text(wed.get("days_to_wedding"))
        if dtw:
            text += f" ({dtw} days away)"
        add(text)
    trial_done = _date_human(wed.get("trial_completed"))
    if trial_done:
        add(f"the trial was completed on {trial_done}")
    add(enum_text("next_step_window_open"))

    # Recall extras: last_service_date (service/slot handled by the dedicated branch).
    last_service = _date_human(p.pop("last_service_date", None))
    if last_service:
        add(f"last service was on {last_service}")

    # Trial follow-up: trial_date + next_session_options.
    trial = take("trial_date", "next_session_options")
    tdate = _date_human(trial.get("trial_date"))
    if tdate:
        add(f"the trial was on {tdate}")
    options = trial.get("next_session_options")
    if isinstance(options, list) and options:
        first = options[0]
        label = first.get("label") if isinstance(first, dict) else first
        add(f"next session {label}" if _scalar_text(label) else None)

    # Chronic refill: molecule_list + stock_runs_out_iso + last_refill.
    refill = take("molecule_list", "stock_runs_out_iso", "last_refill")
    molecules = refill.get("molecule_list")
    if isinstance(molecules, list) and molecules:
        names = ", ".join(str(m).replace("_", " ") for m in molecules if _scalar_text(m))
        add(f"refills for {names}" if names else None)
    runs_out = _date_human(refill.get("stock_runs_out_iso"))
    if runs_out:
        add(f"stock runs out on {runs_out}")
    last_refill = _date_human(refill.get("last_refill"))
    if last_refill:
        add(f"last refill was on {last_refill}")

    # Supply alert: molecule + affected_batches + manufacturer (alert_id dropped).
    supply = take("molecule", "affected_batches", "manufacturer")
    molecule = _scalar_text(supply.get("molecule"))
    if molecule:
        add(f"an alert for {molecule}")
    batches = supply.get("affected_batches")
    if isinstance(batches, list) and batches:
        names = ", ".join(str(b) for b in batches if _scalar_text(b))
        add(f"affected batches: {names}" if names else None)
    add(_scalar_text_key(supply, "manufacturer", "manufacturer"))

    # Category seasonal: season + season_note + trends.
    seasonal = take("season", "season_note", "trends")
    season = _scalar_text(seasonal.get("season"))
    if season:
        add(f"the {season.replace('_', ' ')} season")
    note = enum_text_key(seasonal, "season_note")
    if note:
        add(note)
    trends = seasonal.get("trends")
    if isinstance(trends, list) and trends:
        parts = [str(t).replace("_", " ") for t in trends if _scalar_text(t)]
        add("trending: " + ", ".join(parts[:3]) if parts else None)

    # GBP: verification_path + estimated_uplift_pct (verified flag is a bool).
    gbp = take("verification_path", "estimated_uplift_pct")
    verify = enum_text_key(gbp, "verification_path")
    if verify:
        add(f"the profile can be verified by {verify}")
    uplift = _scalar_text(gbp.get("estimated_uplift_pct"))
    if uplift:
        add(f"estimated uplift {uplift}")

    # Competitor: competitor_name + distance_km + their_offer + opened_date.
    comp = take("competitor_name", "distance_km", "their_offer", "opened_date")
    cname = _scalar_text(comp.get("competitor_name"))
    if cname:
        text = f"a nearby competitor, {cname}"
        dist = _scalar_text(comp.get("distance_km"))
        if dist:
            text += f" (about {dist} km away)"
        add(text)
    offer = _scalar_text(comp.get("their_offer"))
    if offer:
        add(f"their offer: {offer}")
    opened = _date_human(comp.get("opened_date"))
    if opened:
        add(f"opened on {opened}")

    # Review theme: theme + occurrences_30d + trend + common_quote.
    theme_pack = take("theme", "occurrences_30d", "trend", "common_quote")
    theme = _scalar_text(theme_pack.get("theme"))
    if theme:
        text = f"\"{theme.replace('_', ' ')}\""
        occ = _scalar_text(theme_pack.get("occurrences_30d"))
        if occ:
            text += f" mentioned in {occ} recent reviews"
        trend = _scalar_text(theme_pack.get("trend"))
        if trend:
            text += f" ({trend})"
        add(text)
    quote = _scalar_text(theme_pack.get("common_quote"))
    if quote:
        add(f"common review quote: \"{quote}\"")

    # Milestone: metric + value_now + milestone_value.
    milestone = take("metric", "value_now", "milestone_value")
    mname = _scalar_text(milestone.get("metric"))
    vnow = _scalar_text(milestone.get("value_now"))
    if mname and vnow:
        text = f"{mname.replace('_', ' ')} is now {vnow}"
        mval = _scalar_text(milestone.get("milestone_value"))
        if mval:
            text += f" (milestone {mval})"
        add(text)

    # IPL: match + venue + city + match_time_iso.
    ipl = take("match", "venue", "city")
    match = _scalar_text(ipl.get("match"))
    if match:
        text = match
        venue = _scalar_text(ipl.get("venue"))
        city = _scalar_text(ipl.get("city"))
        if venue:
            text += f" at {venue}"
        if city:
            text += f", {city}"
        when = _time_human(p.pop("match_time_iso", None))
        if when:
            text += f" ({when})"
        add(text)

    # Winback: days_since_expiry + perf_dip_pct + lapsed customers.
    winback = take("days_since_expiry", "perf_dip_pct", "lapsed_customers_added_since_expiry")
    expired = _scalar_text(winback.get("days_since_expiry"))
    if expired:
        add(f"the offer expired {expired} days ago")
    dip = _percent(winback.get("perf_dip_pct"))
    if dip:
        add(f"performance changed {dip}% since expiry")
    lapsed = _scalar_text(winback.get("lapsed_customers_added_since_expiry"))
    if lapsed:
        add(f"{lapsed} lapsed customers added since expiry")

    # Customer lapsed: days_since_last_visit + previous_focus + membership months.
    clapsed = take("days_since_last_visit", "previous_focus", "previous_membership_months")
    since = _scalar_text(clapsed.get("days_since_last_visit"))
    if since:
        add(f"the last visit was {since} days ago")
    focus = enum_text_key(clapsed, "previous_focus")
    if focus:
        add(focus)
    months = _scalar_text(clapsed.get("previous_membership_months"))
    if months:
        add(f"previous membership was {months} months")

    # Dormant: days_since_last_merchant_message + last_topic.
    dormant = take("days_since_last_merchant_message", "last_topic")
    quiet = _scalar_text(dormant.get("days_since_last_merchant_message"))
    if quiet:
        add(f"the last merchant message was {quiet} days ago")
    add(enum_text_key(dormant, "last_topic"))

    # CDE: credits + fee (digest_item_id dropped; the digest supplies the item).
    cde = take("credits", "fee")
    credits = _scalar_text(cde.get("credits"))
    if credits:
        add(f"{credits} credits")
    add(enum_text_key(cde, "fee"))

    # Remaining keys are unknown fields: safely ignored rather than guessed.
    return facts


def _scalar_text_key(values: dict[str, Any], key: str, label: str) -> Optional[str]:
    text = _scalar_text(values.get(key))
    return f"{label} {text}" if text else None


def enum_text_key(values: dict[str, Any], key: str) -> Optional[str]:
    value = values.get(key)
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    return _ENUM_TEXT.get(f"{key}:{value}")


def _trigger_facts(trigger: dict[str, Any], kind: str) -> list[dict[str, str]]:
    payload = trigger.get("payload") or {}
    if not isinstance(payload, dict):
        return []
    source = f"trigger:{trigger.get('id', 'unknown')}"
    facts: list[dict[str, str]] = []
    if kind == "recall_due":
        service = _first_present(payload, ("service_due", "service", "treatment"))
        due_date = _first_present(payload, ("due_date", "due"))
        slot = _slot_text(payload)
        if service:
            wording = str(service).replace("_", " ")
            due_human = _date_human(due_date)
            text = f"{wording} is due" + (f" (due {due_human})" if due_human else (f" (due {due_date})" if due_date else ""))
            facts.append({"text": text, "source": source})
        if slot:
            facts.append({"text": f"next opening {slot}", "source": source})
    elif kind == "appointment_tomorrow":
        appointment = _first_present(payload, ("appointment_at", "appointment_time_iso", "appointment_date"))
        if appointment and parse_iso(appointment):
            # Preserve the supplied instant/timezone. The trigger name alone
            # does not establish an appointment or authorize an invented slot.
            facts.append({"text": f"your appointment is scheduled for {appointment}", "source": source})
            service = _first_present(payload, ("service", "treatment"))
            if service:
                facts.append({"text": f"appointment for {service.replace('_', ' ')}", "source": source})
    elif kind == "active_planning_intent":
        topic = _first_present(payload, ("intent_topic", "topic"))
        last_message = _first_present(payload, ("merchant_last_message", "last_message"))
        if topic:
            facts.append({"text": topic.replace("_", " "), "source": source})
        if last_message:
            facts.append({"text": f"you said: \"{last_message}\"", "source": source})
    elif kind == "regulation_change":
        deadline = _first_present(payload, ("deadline_iso", "deadline"))
        if deadline:
            facts.append({"text": f"deadline {deadline[:10]}", "source": source})
        # Raw item IDs (d_2026W17_...) are dropped from grounding: the category
        # digest supplies the grounded item with title and source instead.
    if not facts:
        facts = _humans(trigger, kind)
    return facts


def gather_facts(
    trigger: dict[str, Any],
    merchant: dict[str, Any],
    category: Optional[dict[str, Any]],
    customer: Optional[dict[str, Any]],
    kind: str,
) -> list[dict[str, str]]:
    facts: list[dict[str, str]] = []
    facts.extend(_trigger_facts(trigger, kind))
    merchant_fact = _merchant_fact(merchant, kind)
    if merchant_fact:
        facts.append(merchant_fact)
    if kind in ("research_digest", "curious_ask_due", "cde_opportunity", "regulation_change", "gbp_unverified"):
        payload = trigger.get("payload") or {}
        reference = payload.get("top_item_id") or payload.get("digest_item_id")
        kinds = {"regulation_change": ("compliance",), "cde_opportunity": ("cde",), "research_digest": ("research", "tech", "trend")}.get(kind, ("research", "tech", "trend"))
        digest = _digest_fact(category, kinds, reference, payload.get("top_item"))
        if digest:
            facts.append(digest)
    # Identity/history personalize an established event; they cannot establish
    # that an appointment, trial or refill exists in a placeholder trigger.
    if not any(safe_public_text(fact["text"], category) for fact in facts):
        return []
    customer_fact = _customer_fact(customer)
    if customer_fact and kind in (
        "recall_due",
        "chronic_refill_due",
        "winback_eligible",
        "customer_lapsed_hard",
        "trial_followup",
        "appointment_tomorrow",
        "wedding_package_followup",
    ):
        facts.append(customer_fact)
    return [fact for fact in facts if safe_public_text(fact["text"], category)][:3]


def consent_allows(customer: Optional[dict[str, Any]], kind: str) -> bool:
    if customer is None:
        return False
    consent = customer.get("consent") or {}
    scopes = consent.get("scope")
    if not isinstance(scopes, list):
        return False
    normalized = {str(scope).strip().lower() for scope in scopes if str(scope).strip()}
    if not normalized:
        return False
    allowed = {
        "recall_due": {"recall_reminders", "reminders"},
        "appointment_tomorrow": {"appointment_reminders", "reminders"},
        "chronic_refill_due": {"refill_reminders", "chronic_refill_reminders", "reminders"},
        "trial_followup": {"trial_followup", "appointment_reminders", "promotional_offers", "kids_program_updates", "program_updates"},
        "wedding_package_followup": {"bridal_followup", "bridal_package_followup", "wedding_followup", "promotional_offers"},
        "customer_lapsed_hard": {"winback_offers", "promotional_offers"},
        "winback_eligible": {"winback_offers", "promotional_offers", "offers"},
    }.get(kind, {"promotional_offers", "offers"})
    preferences = customer.get("preferences") or {}
    if preferences.get("reminder_opt_in") is False and kind in ("recall_due", "appointment_tomorrow", "chronic_refill_due"):
        return False
    return bool(allowed & normalized)


class TriggerEngine:
    def __init__(
        self,
        context_store: ContextStore,
        conversation_store: ConversationStore,
        engagement_store: EngagementStore,
        settings: Settings,
    ) -> None:
        self.contexts = context_store
        self.conversations = conversation_store
        self.engagements = engagement_store
        self.settings = settings

    def decide(self, trigger_ids: list[str], now_iso: str) -> list[Decision]:
        evaluated: list[tuple[tuple[int, int, str], Decision]] = []
        for trigger_id in trigger_ids:
            try:
                decision = self.evaluate_one(trigger_id, now_iso)
            except (TypeError, ValueError, AttributeError):
                continue
            if decision is None:
                continue
            urgency = decision.trigger.get("urgency", 0)
            try:
                urgency_value = int(urgency)
            except (TypeError, ValueError):
                urgency_value = 0
            rank = FAMILY_RANK.get(decision.family, 8)
            sort_key = (-urgency_value, rank, decision.trigger.get("id", ""))
            evaluated.append((sort_key, decision))
        evaluated.sort(key=lambda pair: pair[0])
        selected: list[Decision] = []
        merchant_facing_seen: set[str] = set()
        customer_pair_seen: set[tuple[str, str]] = set()
        for _, decision in evaluated:
            if len(selected) >= self.settings.max_actions_per_tick:
                break
            merchant_id = str(decision.merchant.get("merchant_id", ""))
            if decision.send_as == "vera":
                if merchant_id in merchant_facing_seen:
                    continue
                merchant_facing_seen.add(merchant_id)
            else:
                customer_key = str(decision.customer.get("customer_id")) if decision.customer else ""
                pair = (merchant_id, customer_key)
                if pair in customer_pair_seen:
                    continue
                customer_pair_seen.add(pair)
            selected.append(decision)
        return selected

    def evaluate_one(self, trigger_id: str, now_iso: str) -> Optional[Decision]:
        trigger = self.contexts.trigger(trigger_id)
        if not isinstance(trigger, dict):
            return None
        kind = str(trigger.get("kind", "unknown"))
        payload = trigger.get("payload") or {}
        if not isinstance(payload, dict):
            return None
        merchant_id = str(trigger.get("merchant_id") or payload.get("merchant_id") or "")
        customer_id = trigger.get("customer_id") or payload.get("customer_id") or None
        merchant = self.contexts.merchant(merchant_id)
        if not isinstance(merchant, dict):
            return None
        family = FAMILY_BY_KIND.get(kind, fallback_family(kind))
        suppression_key = str(trigger.get("suppression_key") or f"{kind}:{merchant_id}:{customer_id or 'merchant'}")
        if self.engagements.is_opted_out(merchant_id, customer_id):
            return None
        expires_at = parse_iso(str(trigger.get("expires_at") or ""))
        now = parse_iso(now_iso)
        if trigger.get("expires_at") and expires_at is None:
            return None
        if expires_at is not None and now is not None and expires_at <= now:
            return None
        if self.engagements.is_suppressed(merchant_id, suppression_key, str(trigger.get("id", trigger_id))):
            return None
        scope = str(trigger.get("scope", "merchant"))
        customer = self.contexts.customer(str(customer_id)) if customer_id else None
        if scope == "customer":
            if not customer_id or not customer or customer.get("merchant_id") != merchant_id:
                return None
            send_as = "merchant_on_behalf"
            if self.conversations.active_for_customer(merchant_id, str(customer_id)):
                return None
            if not consent_allows(customer, kind):
                return None
        else:
            send_as = "vera"
            customer_id = None
            customer = None
            if self.conversations.active_for_merchant(merchant_id, "vera"):
                return None
        category = self.contexts.category_for_merchant(merchant_id)
        facts = gather_facts(trigger, merchant, category, customer, kind)
        if not facts:
            return None
        return Decision(
            trigger=trigger,
            merchant=merchant,
            category=category,
            customer=customer,
            customer_context_present=customer is not None,
            customer_id=str(customer_id) if customer_id else None,
            kind=kind,
            family=family,
            send_as=send_as,
            cta=CTA_BY_KIND.get(kind, DEFAULT_CTA),
            suppression_key=suppression_key,
            facts=facts,
        )


def fallback_family(kind: str) -> str:
    first_token = kind.split("_")[0] if kind else ""
    if first_token in ("customer", "recall", "refill", "appointment", "winback", "trial", "repeat", "visit"):
        return "customer_action"
    if first_token in ("offer", "promo", "discount", "campaign"):
        return "seasonal"
    return "knowledge"
