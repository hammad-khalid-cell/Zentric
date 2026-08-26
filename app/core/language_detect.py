import re

# Phase 3 — language-reach metric needs to know whether an interaction was handled in
# Roman Urdu (the product's differentiator vs. English-only support). A keyword-list
# heuristic keeps this at zero extra cost/latency, consistent with the rules-first
# pattern already used for intent (DELAY_KEYWORDS/FAQ_KEYWORDS) and frustration
# detection (HUMAN_REQUEST_KEYWORDS/FRUSTRATION_KEYWORDS) in app/graph/nodes.py.
# Binary only (english vs roman_urdu) — a "mixed" bucket is deferred.
ROMAN_URDU_KEYWORDS = [
    "kab", "kab tak", "kahan", "kaise", "kyun", "kyu", "kitna", "kitne",
    "mera", "meri", "mujhe", "humein", "hamara", "aap", "ap", "tum",
    "hai", "hain", "tha", "thi", "nahi", "nhi", "haan", "han",
    "abhi", "abhi tak", "der", "bohot", "bahut", "acha", "theek", "thik",
    "shukriya", "bhejo", "bhejein", "bata", "batao", "chahiye", "karo",
    "kar do", "wapas", "parcel kahan", "kaha hai", "delivery kab",
    "gussa", "pareshan", "shikayat", "faltu", "bakwas", "ghatiya",
    "banda", "insaan", "yaar", "acha ji", "theek hai", "ok ji",
]

_PATTERNS = [re.compile(r"\b" + re.escape(kw) + r"\b", re.IGNORECASE) for kw in ROMAN_URDU_KEYWORDS]


def detect_language(text: str) -> str:
    """Returns 'roman_urdu' if the message contains any Roman Urdu marker word,
    else 'english'. A cheap heuristic, not a real language classifier — good enough
    for a reach-percentage metric."""
    for pattern in _PATTERNS:
        if pattern.search(text):
            return "roman_urdu"
    return "english"


# A tracking number is the one thing customers routinely send on its own, and it is
# language-neutral by construction.
_TRACKING_TOKEN = re.compile(r"\b[A-Z]{2,5}\d{4,10}\b", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z]{2,}")


def has_language_signal(text: str) -> bool:
    """Does this message actually reveal which language the customer is speaking?

    `detect_language` is binary and must return something, so it calls a bare tracking
    number "english" — harmless when averaging a reach metric over thousands of rows,
    wrong when the answer is used as an instruction to mirror a language. That is what
    put one English reply in the middle of an otherwise Roman Urdu conversation: the
    customer sent `trk47901`, which contains no language at all, and the model had
    nothing to mirror.

    True only when a real word survives stripping tracking numbers and digits.
    """
    remainder = _TRACKING_TOKEN.sub(" ", text or "")
    return bool(_WORD.search(remainder))
