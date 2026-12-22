"""Map courier reason codes / free text (English, Hindi, Gujarati, Hinglish) to an NdrReason."""

import re

from app.models.enums import NdrReason

# Keyword → reason. Checked in order; first match wins. Lower-case, transliterated and native script.
_KEYWORDS: list[tuple[NdrReason, tuple[str, ...]]] = [
    (
        NdrReason.REFUSED,
        (
            "refus",
            "reject",
            "not interested",
            "nahi chahiye",
            "nahin chahiye",
            "नहीं चाहिए",
            "mana kar",
            "joitu nathi",
            "જોઈતું નથી",
            "cancel",
        ),
    ),
    (NdrReason.COD_NOT_READY, ("cod", "cash not", "payment not ready", "paise nahi", "paisa nahi")),
    # Unambiguous address problems come before "not available", generic "address" comes last.
    (
        NdrReason.ADDRESS_ISSUE,
        (
            "wrong address",
            "address not found",
            "incomplete address",
            "address incomplete",
            "address issue",
            "pincode",
            "location not found",
            "wrong area",
            "pata galat",
            "गलत पता",
            "ખોટું સરનામું",
        ),
    ),
    (
        NdrReason.CUSTOMER_RESCHEDULED,
        ("reschedul", "future delivery", "later date", "kal", "parso", "deliver tomorrow", "kale", "કાલે"),
    ),
    (NdrReason.PREMISES_CLOSED, ("closed", "band tha", "door locked", "locked")),
    (
        NdrReason.CUSTOMER_UNAVAILABLE,
        (
            "unavailable",
            "not available",
            "not reachable",
            "no response",
            "not answering",
            "switched off",
            "phone off",
            "out of station",
            "ghar pe nahi",
            "ghar par nahi",
            "घर पर नहीं",
            "ghare nathi",
            "ઘરે નથી",
        ),
    ),
    (NdrReason.ADDRESS_ISSUE, ("address", "addr", "landmark", "incomplete", "पता", "સરનામું")),
]


def classify_reason(text: str | None, code: str | None = None, code_map: dict[str, str] | None = None) -> NdrReason:
    """Courier-specific code map first, then keyword matching on the free text."""
    if code and code_map and code.upper() in code_map:
        try:
            return NdrReason(code_map[code.upper()])
        except ValueError:
            pass
    t = (text or "").lower()
    for reason, words in _KEYWORDS:
        if any(_matches(w, t) for w in words):
            return reason
    return NdrReason.OTHER


def _matches(word: str, text: str) -> bool:
    if word.isascii() and len(word) <= 4:
        # short words must stand alone: "kal" should not match "kalyan", "cod" not "code"
        return re.search(rf"\b{re.escape(word)}\b", text) is not None
    return word in text
