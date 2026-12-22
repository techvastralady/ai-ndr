"""Phone number normalisation (India-first) to E.164."""

import re

_DIGITS = re.compile(r"\D")


def normalize_phone(raw: str | None, default_country: str = "91") -> str | None:
    """Return E.164 (+<country><number>) or None if it cannot be a phone number."""
    if not raw:
        return None
    raw = raw.strip()
    plus = raw.startswith("+")
    digits = _DIGITS.sub("", raw)
    if plus:
        candidate = digits
    elif digits.startswith("00"):
        candidate = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):  # 0XXXXXXXXXX (Indian trunk prefix)
        candidate = default_country + digits[1:]
    elif len(digits) == 10:
        candidate = default_country + digits
    elif len(digits) == 12 and digits.startswith(default_country):
        candidate = digits
    else:
        candidate = digits
    if not 8 <= len(candidate) <= 15:
        return None
    return "+" + candidate


def is_indian_mobile(e164: str | None) -> bool:
    """Real Indian mobile numbers are +91 followed by 10 digits starting 6-9."""
    return bool(e164 and re.fullmatch(r"\+91[6-9]\d{9}", e164))


def mask_phone(e164: str | None) -> str:
    """For logs and lists: keep country code and last 4 digits."""
    if not e164:
        return ""
    return e164[:3] + "*" * max(0, len(e164) - 7) + e164[-4:]
