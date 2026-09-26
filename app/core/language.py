"""Active response-language resolution for one reply.

`merchant.identity.languages` lists the languages a merchant supports; it is a
capability, not a standing instruction to use Hinglish. The ACTIVE language of
a single response is resolved deterministically per turn (no network, no model
calls), following the documented challenge semantics:

1. Explicit customer preference (`customer.identity.language_pref`) wins and is
   never overridden by the current message language — the challenge penalizes
   ignoring the language preference ("hi-en mix" merchant getting pure English).
2. Confident language of the current incoming message: Devanagari script, or
   two or more unambiguous romanized-Hindi words (and more than any English
   markers), select Hinglish; three or more unambiguous English words with no
   Hindi markers select English. The English bar is deliberately higher than
   the Hinglish bar: code-mix is "encouraged where the language pref says hi",
   so ambiguity must never strip Hinglish from a Hindi-capable merchant.
3. Otherwise the conversation's established language (its most recent bot
   outbound) keeps an ambiguous turn consistent instead of flapping languages
   mid-conversation.
4. Otherwise merchant supported languages (any Hindi-family entry -> Hinglish).
5. Otherwise English.
"""
import re
from typing import Any, Optional

_HI_PATTERN = re.compile(r"\b(hi|hindi|hinglish)\b", re.I)
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

# Unambiguous romanized-Hindi words: never ordinary English words. Shared or
# risky tokens ("ok", "hi", "no", "na", "do", "main", "hum") are deliberately
# absent so mixed-casualty messages stay ambiguous and fall through.
HINGLISH_WORDS = frozenset({
    # affirmation / negation
    "haan", "haanji", "hanji", "nahi", "nahin", "nhi", "mat", "bilkul",
    "zaroor", "jaroor",
    # question words
    "kya", "kyu", "kyun", "kyon", "kaise", "kaisa", "kaisi", "kab", "kahan",
    "kahaan", "kaun", "kitna", "kitni", "kitne",
    # pronouns / possessives
    "mujhe", "mujhko", "aap", "aapka", "aapke", "aapki", "aapko", "apna",
    "apni", "apne", "tum", "tumhara", "tumhari", "tumko", "tumse", "mera",
    "meri", "mere", "hamara", "hamari", "hamein", "isko", "usko", "iska",
    "uski", "isme", "usme",
    # common verbs / auxiliaries
    "kar", "karo", "karna", "karne", "karen", "karta", "karti", "karte",
    "kijiye", "kariye", "karein", "kriye", "hai", "hain", "hoga", "hogi",
    "hona", "hone", "hota", "hoti", "hote", "raha", "rahi", "rahe", "hua",
    "hui", "hue", "gaya", "gayi", "gaye", "chahiye", "chahta", "chahti",
    "chahte", "bata", "batao", "bataiye", "batayein", "batana", "bhej",
    "bhejo", "bhejiye", "bhejna", "dekh", "dekho", "dekhiye", "dekha",
    "suno", "suniye", "suna", "samajh", "samjha", "samjhi", "samjho",
    "rukna", "ruko", "rukiye", "chalo", "chal", "chalega", "chalein",
    "chalta", "chalu", "shuru", "aana", "aao", "aaiye", "jaana", "jao",
    "jaiye", "dena", "denge", "dijiye", "lena", "lenge", "lijiye",
    "milega", "milegi", "hoon", "baat",
    # adjectives / adverbs / particles
    "theek", "thik", "acha", "accha", "achha", "achi", "sahi", "galat",
    "thoda", "bahut", "bohat", "bhut", "zyada", "jyada", "abhi", "aaj",
    "kal", "waqt", "samay", "pehle", "pahle", "phir", "baad", "bhi", "toh",
    "tho", "mein", "aur", "yaani", "matlab", "waise", "aise", "ek", "liye",
    "taraf", "raat", "subah", "shaam",
    # greetings / courtesy
    "shukriya", "dhanyavad", "dhanyavaad", "namaste", "namaskar", "kripya",
    # everyday nouns
    "paisa", "paise", "rupaye", "bhai", "yaar", "dost",
})

# Unambiguous English words: never romanized-Hindi words.
ENGLISH_WORDS = frozenset({
    # function words
    "the", "and", "but", "for", "with", "from", "about", "over", "under",
    "after", "before", "when", "where", "why", "how", "what", "whats",
    "which", "who", "can", "could", "should", "would", "will", "shall",
    "must", "not", "does", "did", "doing", "done", "you", "your", "yours",
    "they", "them", "their", "this", "that", "these", "those", "there",
    "here", "now", "then", "next", "later", "tomorrow", "today", "yesterday",
    "ok", "lets", "let", "it", "its", "we", "our", "my",
    # courtesy
    "please", "thanks", "thank", "okay", "yes", "sure",
    # engagement vocabulary
    "share", "send", "update", "updates", "price", "cost", "book", "booking",
    "confirm", "confirmed", "proceed", "draft", "ready", "wait", "service",
    "services", "business", "customer", "customers", "offer", "offers",
    "message", "call", "profile", "review", "reviews", "appointment",
    "reminder", "reminders", "account",
})


def _hi_preference(value: Any) -> bool:
    return bool(_HI_PATTERN.search(str(value or "")))


def _merchant_languages(merchant: Any) -> list[str]:
    languages = ((merchant or {}).get("identity") or {}).get("languages", [])
    if isinstance(languages, str):
        return [languages]
    if isinstance(languages, list):
        return [str(language) for language in languages]
    return []


def detect_message_language(message: Any) -> Optional[str]:
    """Return 'english' or 'hinglish' when the message is confident, else None.

    Ambiguous and very short messages return None so callers fall through to
    the established conversation / merchant default instead of guessing.
    """
    text = str(message or "")
    if not text.strip():
        return None
    if _DEVANAGARI.search(text):
        return "hinglish"
    words = re.findall(r"[a-z]+", text.lower().replace("'", ""))
    if not words:
        return None
    hindi = sum(1 for word in words if word in HINGLISH_WORDS)
    english = sum(1 for word in words if word in ENGLISH_WORDS)
    if hindi >= 2 and hindi >= english:
        return "hinglish"
    if english >= 3 and hindi == 0:
        return "english"
    return None


def _established_language(conversation: Any) -> Optional[str]:
    bodies = getattr(conversation, "bot_bodies", None)
    if not bodies:
        return None
    return detect_message_language(bodies[-1])


def resolve_active_language(
    merchant: Any,
    customer: Any,
    incoming_message: Any = "",
    conversation: Any = None,
) -> str:
    """Resolve the ACTIVE response language for this turn: 'english' or 'hinglish'."""
    preference = ((customer or {}).get("identity") or {}).get("language_pref")
    if preference:
        return "hinglish" if _hi_preference(preference) else "english"
    detected = detect_message_language(incoming_message)
    if detected:
        return detected
    established = _established_language(conversation)
    if established:
        return established
    if any(_hi_preference(language) for language in _merchant_languages(merchant)):
        return "hinglish"
    return "english"


def language_directive(
    merchant: Any,
    customer: Any,
    incoming_message: Any = "",
    conversation: Any = None,
) -> str:
    """LLM-facing instruction naming the resolved active language."""
    if resolve_active_language(merchant, customer, incoming_message, conversation) == "hinglish":
        return ("write the reply in natural Hindi-English code-mix (Hinglish), "
                "matching the merchant's current language")
    return "write the reply in English"
