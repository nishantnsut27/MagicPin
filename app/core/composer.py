import re
from typing import Any, Optional

from app.core.language import resolve_active_language
from app.core.trigger_engine import Decision
from app.core.validation import safe_public_text

ARTIFACT_BY_KIND: dict[str, str] = {
    "recall_due": "recall reminder",
    "chronic_refill_due": "refill reminder",
    "appointment_tomorrow": "appointment confirmation",
    "winback_eligible": "win-back offer",
    "trial_followup": "trial follow-up",
    "customer_lapsed_hard": "win-back offer",
    "wedding_package_followup": "package draft",
    "active_planning_intent": "plan",
    "regulation_change": "compliance checklist",
    "gbp_unverified": "profile fix",
    "festival_upcoming": "festival offer draft",
    "category_seasonal": "seasonal campaign draft",
    "ipl_match_today": "match-day plan",
    "supply_alert": "stock alert",
    "renewal_due": "renewal summary",
    "perf_dip": "performance fix",
    "seasonal_perf_dip": "performance fix",
    "perf_spike": "growth plan",
    "competitor_opened": "response plan",
    "milestone_reached": "thank-you post draft",
    "review_theme_emerged": "review response draft",
    "research_digest": "summary",
    "curious_ask_due": "answer draft",
    "cde_opportunity": "CDE plan",
    "dormant_with_vera": "quick recap",
}

CTA_QUESTION_BY_KIND: dict[str, str] = {
    "recall_due": "Shall I book {slot}?",
    "chronic_refill_due": "Want me to set the refill reminder?",
    "appointment_tomorrow": "Shall I confirm the appointment?",
    "winback_eligible": "Want me to send it to them?",
    "trial_followup": "Want me to follow up with them?",
    "customer_lapsed_hard": "Want me to reach out to them?",
    "wedding_package_followup": "Shall I share the draft?",
    "active_planning_intent": "Shall I draft it?",
    "regulation_change": "Want a short checklist?",
    "gbp_unverified": "Want me to walk you through it?",
    "festival_upcoming": "Shall I draft the offer?",
    "category_seasonal": "Shall I draft the campaign?",
    "ipl_match_today": "Want the plan?",
    "supply_alert": "Want me to flag alternatives?",
    "renewal_due": "Shall I prepare the renewal?",
    "research_digest": "Want the full summary?",
    "curious_ask_due": "Want the details?",
    "cde_opportunity": "Want the registration details?",
    "perf_dip": "Want the fix list?",
    "seasonal_perf_dip": "Want the fix list?",
    "perf_spike": "Want to capitalise on it?",
    "competitor_opened": "Want the local picture?",
    "milestone_reached": "Shall I draft the post?",
    "review_theme_emerged": "Want a response draft?",
    "dormant_with_vera": "Want to pick one to start?",
}

DEFAULT_CTA_QUESTION = "Shall I proceed?"

# Audience-correct CTAs for kinds whose merchant-facing question addresses "them"
# (the merchant's customers). A customer-facing send (merchant_on_behalf) must
# address the recipient directly instead.
CUSTOMER_CTA_BY_KIND: dict[str, str] = {
    "winback_eligible": "Would you like to plan another visit?",
    "trial_followup": "Would you like to choose your next session?",
    "customer_lapsed_hard": "Would you like help getting started again?",
}

OPEN_CTA_BY_KIND: dict[str, str] = {
    "research_digest": "open_ended",
    "curious_ask_due": "open_ended",
    "perf_dip": "open_ended",
    "seasonal_perf_dip": "open_ended",
    "perf_spike": "open_ended",
    "competitor_opened": "open_ended",
    "milestone_reached": "open_ended",
    "review_theme_emerged": "open_ended",
    "dormant_with_vera": "open_ended",
}


def _merchant_identity(merchant: Optional[dict[str, Any]]) -> dict[str, Any]:
    identity = (merchant or {}).get("identity")
    return identity if isinstance(identity, dict) else {}


def _public_name(value: Any) -> str:
    # Context-supplied names are untrusted data; only safe names reach a body.
    name = str(value or "").strip()
    return name if name and safe_public_text(name) else ""


def _active_offer_titles(merchant: Optional[dict[str, Any]], category: Optional[dict[str, Any]]) -> list[str]:
    offers = (merchant or {}).get("offers") or []
    titles: list[str] = []
    if not isinstance(offers, list):
        return titles
    for offer in offers:
        if not isinstance(offer, dict) or offer.get("status") != "active":
            continue
        title = _public_name(offer.get("title"))
        if title and safe_public_text(title, category):
            titles.append(title)
        if len(titles) >= 3:
            break
    return titles


def _no_facts_commitment_body(
    merchant: Optional[dict[str, Any]],
    category: Optional[dict[str, Any]],
    customer: Optional[dict[str, Any]],
    conversation: Any,
    hinglish: bool,
) -> str:
    # No-facts commitment: there is no draft to hand over yet, so the grounded
    # next step is to ask for the minimum missing information (the topic),
    # offering the merchant's actual active offers as concrete options. Nothing
    # is invented: every name and offer title comes from the pushed context.
    if conversation.send_as == "merchant_on_behalf":
        customer_name = _public_name(((customer or {}).get("identity") or {}).get("name"))
        business = _public_name(_merchant_identity(merchant).get("name")) or ("business" if hinglish else "the business")
        if hinglish:
            return (f"Bilkul{', ' + customer_name if customer_name else ''}. "
                    f"Batayein kya book ya confirm karna hai; arrangements {business} se seedhe confirm kijiye.")
        return (f"Happy to help{', ' + customer_name if customer_name else ''}. "
                f"Tell me what you'd like to book or confirm, and please confirm arrangements directly with {business}.")
    owner = _public_name(_merchant_identity(merchant).get("owner_first_name"))
    vocative = f", {owner}" if owner else ""
    titles = _active_offer_titles(merchant, category)
    if titles:
        listed = "; ".join(titles)
        if hinglish:
            return (f"Perfect{vocative}. Yeh raha agla step: batayein kaunsa offer feature karein — "
                    f"aapke active offers: {listed} — taaki main sahi draft taiyaar kar sakun.")
        return (f"Perfect{vocative}. Here is the next step: tell me which offer to feature — "
                f"your active ones: {listed} — so I can prepare the right draft.")
    if hinglish:
        return (f"Perfect{vocative}. Yeh raha agla step: batayein kaunsi service ya business update "
                f"feature karni hai taaki main sahi draft taiyaar kar sakun.")
    return (f"Perfect{vocative}. Here is the next step: tell me which service or business update "
            f"to feature so I can prepare the right draft.")


def _prefers_hinglish(
    merchant: Optional[dict[str, Any]],
    customer: Optional[dict[str, Any]],
    incoming_message: str = "",
    conversation: Any = None,
) -> bool:
    # Supported languages (merchant.identity.languages) are capability, not a
    # standing Hinglish instruction. The active language is resolved per turn:
    # explicit customer preference first, then the current message language,
    # then the conversation's established language, then merchant languages.
    return resolve_active_language(merchant, customer, incoming_message, conversation) == "hinglish"


def _salutation(decision: Decision) -> str:
    identity = _merchant_identity(decision.merchant)
    owner = str(identity.get("owner_first_name") or "").strip()
    name = str(identity.get("name") or "").strip()
    voice = (decision.category or {}).get("voice") or {}
    examples = voice.get("salutation_examples") if isinstance(voice, dict) else None
    if isinstance(examples, list) and examples and owner:
        # Category examples use varied tokens: {first_name}, {chef_or_owner_first_name},
        # {pharmacist_name}, ... — substitute every {token} with the owner first name.
        salutation = re.sub(r"\{[a-zA-Z_ ]+\}", lambda _: owner, str(examples[0])).strip()
        return re.sub(r"\bDr\.\s+Dr\.\s*", "Dr. ", salutation)
    if owner:
        return f"Hi {owner}"
    if name:
        return f"Hello {name} team"
    return "Hello"


def _fact_sentence(decision: Decision, index: int = 0) -> str:
    if index < len(decision.facts):
        return str(decision.facts[index].get("text", "")).strip()
    return ""


def _cta_question(decision: Decision, customer_audience: bool = False) -> str:
    if customer_audience:
        override = CUSTOMER_CTA_BY_KIND.get(decision.kind)
        if override:
            return override
    base = CTA_QUESTION_BY_KIND.get(decision.kind, DEFAULT_CTA_QUESTION)
    if "{slot}" in base:
        slot = _slot_from_decision(decision)
        base = base.replace("{slot}", slot) if slot else "Shall I go ahead?"
    return base


def _slot_from_decision(decision: Decision) -> Optional[str]:
    payload = decision.trigger.get("payload") or {}
    if not isinstance(payload, dict):
        return None
    slots = payload.get("available_slots")
    if isinstance(slots, list) and slots:
        first = slots[0]
        if isinstance(first, dict):
            return str(first.get("label") or first.get("iso") or "").strip() or None
        return str(first).strip() or None
    return None


class FallbackComposer:
    def compose_proactive(self, decision: Decision, conversation_id: str, now_iso: str, *, deadline: Optional[float] = None) -> dict[str, Any]:
        merchant_id = str(decision.merchant.get("merchant_id", ""))
        trigger_id = str(decision.trigger.get("id", "")) or None
        suppression_key = decision.suppression_key
        template_name = f"vera_{decision.kind}"
        first_fact = _fact_sentence(decision, 0)
        second_fact = _fact_sentence(decision, 1)
        hinglish = _prefers_hinglish(decision.merchant, decision.customer)

        if decision.send_as == "merchant_on_behalf":
            customer_name = ""
            if decision.customer:
                identity = decision.customer.get("identity") or {}
                if isinstance(identity, dict):
                    customer_name = str(identity.get("name") or "").strip()
            merchant_name = str(_merchant_identity(decision.merchant).get("name") or "us")
            lead = f"Hi {customer_name}," if customer_name else "Hi,"
            body = (f"{lead} {merchant_name} ki taraf se aapke liye ek update. " if hinglish
                    else f"{lead} quick note from {merchant_name}. ")
            if first_fact:
                body += f"{first_fact[0].upper() + first_fact[1:]}. "
            if second_fact:
                body += f"{second_fact[0].upper() + second_fact[1:]}. "
            question = _cta_question(decision, customer_audience=True)
            if decision.cta == "none":
                body = body.strip()
            else:
                body += question
            rationale = f"{decision.kind} for customer; merchant-on-behalf reminder with one CTA"
        else:
            salutation = _salutation(decision)
            body = f"{salutation}, aapke liye ek update: " if hinglish else f"{salutation}, "
            if first_fact:
                body += f"{first_fact[0].upper() + first_fact[1:]}. "
            if second_fact:
                body += f"{second_fact[0].upper() + second_fact[1:]}. "
            question = _cta_question(decision)
            if decision.cta == "none":
                body = body.strip()
            else:
                body += question
            rationale = f"{decision.kind} trigger; grounded fact with one {decision.cta} CTA"

        return {
            "conversation_id": conversation_id,
            "merchant_id": merchant_id,
            "customer_id": decision.customer_id,
            "send_as": decision.send_as,
            "trigger_id": trigger_id,
            "template_name": template_name,
            "template_params": [body.strip()],
            "body": body.strip(),
            "cta": decision.cta,
            "suppression_key": suppression_key,
            "rationale": rationale,
            "_facts": [dict(fact) for fact in decision.facts],
        }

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
        deadline: Optional[float] = None,
    ) -> dict[str, Any]:
        first_fact = str(facts[0].get("text", "")).strip() if facts else ""
        artifact = ARTIFACT_BY_KIND.get(str(conversation.meta.get("kind", "")), "follow-up")
        hinglish = _prefers_hinglish(merchant, customer, incoming_message, conversation)
        if intent == "commitment":
            if facts:
                draft = ". ".join(f["text"] for f in facts[:2])
                body = (f"Aapke liye {artifact} ka draft: {draft}." if hinglish
                        else f"Here is the {artifact} draft: {draft}.")
                if conversation.send_as == "merchant_on_behalf":
                    body = (f"Aapke next step ki details: {draft}. Arrangements seedhe business se confirm kijiye." if hinglish
                            else f"Here are the details for your next step: {draft}. Please confirm arrangements directly with the business.")
            else:
                body = _no_facts_commitment_body(merchant, category, customer, conversation, hinglish)
            return {"action": "send", "body": body, "cta": "none", "rationale": "honoring acceptance with an actual draft or concrete next step"}

        if intent == "hostile":
            return {"action": "end", "rationale": "recipient is frustrated; closing without another pitch"}

        if intent == "off_topic":
            body = ("Main aapke business updates aur customer engagement mein madad kar sakti hoon. Usi par wapas aayein?" if hinglish
                    else "I can help with business updates and customer engagement. Shall we return to that?")
            return {"action": "send", "body": body, "cta": "binary_yes_no", "rationale": "politely redirecting an unrelated request"}

        if intent == "auto_reply":
            if auto_reply_streak <= 1:
                ask = f"{first_fact[0].upper() + first_fact[1:]}." if first_fact else "I have a short update for you."
                return {
                    "action": "send",
                    "body": (f"Jab aapke paas waqt ho: {ask} Shall I go ahead?" if hinglish
                             else f"No rush — whenever you get a minute: {ask} Shall I go ahead?"),
                    "cta": "binary_yes_no",
                    "rationale": "likely automated reply; one gentle prompt before backing off",
                }
            if auto_reply_streak == 2:
                return {"action": "wait", "wait_seconds": 3600, "rationale": "repeated automated reply; backing off briefly"}
            return {"action": "end", "rationale": "repeated automated replies; ending to avoid wasting the session"}

        if intent == "opt_out":
            return {"action": "end", "rationale": "merchant asked to stop messaging; ending and suppressing future outreach"}

        if intent == "reject_hard":
            return {"action": "end", "rationale": "merchant declined; closing the conversation gracefully"}

        if intent == "delay":
            return {"action": "wait", "wait_seconds": 604800, "rationale": "merchant asked to reconnect later; waiting as requested"}

        if intent == "objection":
            if conversation.meta.get("objection_count", 0) >= 2:
                return {"action": "wait", "wait_seconds": 259200, "rationale": "objection repeated; giving the merchant space"}
            reframe = f"{first_fact[0].upper() + first_fact[1:]}." if first_fact else "I can tailor this to fit."
            return {
                "action": "send",
                "body": (f"Aapki baat samajh aayi. {reframe} Want me to make it lighter?" if hinglish
                         else f"Fair point. {reframe} Want me to make it lighter?"),
                "cta": "binary_yes_no",
                "rationale": "addressing the objection once with a lighter option",
            }

        if intent == "question":
            if re.search(r"\b(price|cost|much|kitna)\b", incoming_message, re.I):
                offers = (merchant or {}).get("offers") or []
                active = [o for o in offers if isinstance(o, dict) and o.get("status") == "active" and o.get("title")]
                # State the available offers explicitly; never silently assign
                # the first offer's price to a different service in the question.
                titles = "; ".join(str(o["title"]) for o in active[:3])
                body = f"The active offers listed are: {titles}. I don't have prices for other services." if active else "I don't have an exact price for that in the current details."
                if hinglish:
                    body = (f"Aapke liye available offers: {titles}. Baaki services ki prices mere paas nahi hain." if active
                            else "Is service ki exact price mere paas nahi hai; aapke liye price confirm nahi kar sakti.")
                return {"action": "send", "body": body, "cta": "none", "rationale": "answering from active offers without inventing a price"}
            if first_fact:
                return {
                    "action": "send",
                    "body": (f"Aapke liye details: {first_fact}. Want me to take the next step?" if hinglish
                             else f"Happy to share: {first_fact}. Want me to take the next step?"),
                    "cta": "binary_yes_no",
                    "rationale": "answering the question with a grounded fact plus next step",
                }
            return {
                "action": "send",
                "body": ("Woh details mere paas nahi hain. Aapki service ya business update ke baare mein batayein." if hinglish
                         else "I don't have those details yet. Please share the service or business update you mean."),
                "cta": "none",
                "rationale": "answering without inventing specifics absent context",
            }

        if intent == "unknown":
            body = (
                "Maaf kijiye, main clearly samajh nahi payi. Kya aap batayenge ki aap kis offer ya business update ke baare mein baat kar rahe hain?"
                if hinglish
                else "Sorry, I didn't quite catch that. Could you share which offer or business update you'd like to discuss?"
            )
            return {
                "action": "send",
                "body": body,
                "cta": "open_ended",
                "rationale": "clarifying an ambiguous message instead of assuming continuation",
            }

        is_final_turn = bool(getattr(conversation, "meta", None) and conversation.meta.get("is_final_turn"))
        core = f"{first_fact[0].upper() + first_fact[1:]}." if first_fact else "Back to the point: I have something concrete for you."
        if is_final_turn:
            return {
                "action": "send",
                "body": (f"Aapke samay ke liye shukriya. {core} Jab bhi tayyar hon, batayiega." if hinglish
                         else f"Thanks for your time. {core} Reach out whenever you're ready to take the next step."),
                "cta": "none",
                "rationale": "graceful final-turn closing with grounded context",
            }
        return {
            "action": "send",
            "body": (f"Aapke message ke liye shukriya. {core} Shall I go ahead?" if hinglish
                     else f"Thanks for the note. {core} Shall I go ahead?"),
            "cta": "binary_yes_no",
            "rationale": "continuing the conversation on-mission with one CTA",
        }
