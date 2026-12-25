"""Per-brand agent settings on top of the owner's kit defaults.

The kit's `settings` table holds defaults and "ADD ..." placeholders. Each brand overrides them here. The agent never
speaks a placeholder: sentences that need a missing value are dropped (engine._fill), and the dashboard lists what is
still missing so the brand can fill it in.
"""

import re
import sys
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.phone import normalize_phone
from app.models import Brand, BrandSettings
from app.tenancy.repository import TenantRepository

LANGUAGES = {"hi": "Hindi / Hinglish", "en": "English"}
CALL_HOURS_MIN, CALL_HOURS_MAX = "09:00", "21:00"  # legal calling window (TRAI); campaigns enforce it too


@dataclass(frozen=True)
class Spec:
    label: str
    kind: str  # text | yesno | choice | phone | hours | int
    help: str = ""
    options: tuple[str, ...] = ()
    lo: int = 0
    hi: int = 0
    max_len: int = 300


SPECS: dict[str, Spec] = {
    "agent_name": Spec("Agent name", "text", "The name the agent introduces itself with.", max_len=30),
    "agent_gender": Spec("Agent gender", "choice", "Used for Hindi verb forms and voice choice.", ("female", "male")),
    "support_number": Spec("Customer support number", "phone", "Read out when a customer asks how to reach you."),
    "human_transfer_number": Spec("Human transfer number", "phone", "Where calls are transferred to a person."),
    "human_hours": Spec("Human team hours", "hours", "Outside these hours a transfer becomes a callback."),
    "calling_window": Spec("Default calling window", "hours", "Default for new campaigns; always within 09:00-21:00."),
    "max_delivery_attempts": Spec(
        "Courier delivery attempts", "int", "On the last attempt the agent only requests one more try.", lo=1, hi=5
    ),
    "max_hold_days": Spec(
        "Days the courier holds a parcel",
        "int",
        "Working days after today (Sundays skipped unless Sunday delivery): the latest date the agent may offer.",
        lo=1,
        hi=7,
    ),
    "sunday_delivery": Spec("Sunday delivery", "yesno"),
    "open_box_allowed": Spec("Open box before paying", "yesno"),
    "upi_on_delivery": Spec("UPI accepted by the rider", "yesno"),
    "prepaid_offer": Spec("Prepaid offer", "text", "Offered to COD customers once; NONE for no offer.", max_len=200),
    "return_policy": Spec("Return policy (one or two sentences)", "text"),
    "refund_policy": Spec("Refund policy (one or two sentences)", "text"),
    "retention_days": Spec(
        "Keep customer details for (days)",
        "int",
        "After this, call transcripts are cleared and customers whose deliveries are closed are anonymised.",
        lo=7,
        hi=730,
    ),
    # Owner's decision (2026-12-24): the agent says the store the customer ordered from, not the courier account
    "store_names": Spec(
        "Store names said on calls",
        "text",
        "One per line, store channel = name the agent says, e.g. mayasilk = Maya Silk. Unlisted stores are read as "
        "written; orders without a store use the brand name.",
        max_len=2000,
    ),
    "call_recording": Spec("Calls are recorded", "yesno", "If yes, the agent says so when asked."),
    "cancel_charge": Spec("Cancellation charge (one sentence)", "text"),
}


def _koyal_available() -> bool:
    from app.core.config import get_settings

    s = get_settings()
    return bool(s.koyal_enabled and s.plivo_auth_id and s.plivo_auth_token)


def _kokoro_available() -> bool:
    from app.voice.services import KokoroTTS

    return KokoroTTS.available()


def _piper_available() -> bool:
    from app.voice.services import PiperTTS

    return PiperTTS.available()


VOICE_ENGINES: list[dict[str, Any]] = [
    {
        "id": "mock",
        "label": "Mock (silent test audio)",
        "available": True,
        "languages": ["hi", "en"],
        "note": "For tests and the simulator; not a real voice.",
    },
    {
        "id": "windows-sapi",
        "label": "Windows built-in voices (development only)",
        "available": sys.platform == "win32",
        "languages": ["en"],
        "note": "English only on the dev PC. Not for production.",
    },
    {
        "id": "plivo-koyal",
        "label": "Plivo Koyal (Hindi + English, natural; paid per character)",
        "available": _koyal_available(),
        "languages": ["hi", "en"],
        "note": "Owner's plan B voice. About ₹0.65 per 1,000 characters (Plivo console, 2026-12-23). Off until the "
        "owner approves it (KOYAL_ENABLED) and Plivo keys are set. Voice name = Koyal voice_id from the Plivo console.",
    },
    {
        "id": "kokoro-english",
        "label": "Natural English voices on this PC (Kokoro: af_heart, af_bella, bf_emma, af_nicole)",
        "available": _kokoro_available(),
        "languages": ["en"],
        "note": "Weights Apache-2.0 (commercial use allowed); runtime uses espeak-ng (GPL): licence review before "
        "production. English only.",
    },
    {
        "id": "piper-hindi",
        "label": "Hindi voices on this PC (Piper: priyamvada, pratham, rohan), evaluation only",
        "available": _piper_available(),
        "languages": ["hi"],
        "note": "Non-commercial voice licences: for listening in the dashboard on this PC only. Live calls refuse it.",
    },
    {
        "id": "indic-parler-tts",
        "label": "Indic Parler-TTS (Apache-2.0)",
        "available": False,
        "languages": ["hi", "en"],
        "note": "Not installed: gated download, the owner must accept its terms on Hugging Face first.",
    },
    {
        "id": "maya2-native",
        "label": "Maya 2 Native (Apache-2.0)",
        "available": False,
        "languages": ["hi", "en"],
        "note": "Not installed: needs a GPU and owner approval.",
    },
]
RATE_KEYS = {
    "telephony_inr_per_min": "Phone line, ₹ per billed minute",
    "per_call_inr": "Fixed charge per call attempt, ₹",
    "monthly_fixed_inr": "Fixed monthly costs (servers etc.), ₹",
}


def _hhmm(v: str) -> int:
    h, m = v.split(":")
    return int(h) * 60 + int(m)


def validate(key: str, value: Any) -> str:
    spec = SPECS.get(key)
    if spec is None:
        raise AppError(f"Unknown setting: {key}")
    v = str(value).strip()
    if spec.kind == "text":
        if not v or len(v) > spec.max_len:
            raise AppError(f"{spec.label}: 1-{spec.max_len} characters")
        if v.upper().startswith("ADD "):
            raise AppError(f"{spec.label}: enter the real value")
        return v
    if spec.kind == "yesno":
        if v.lower() not in ("yes", "no"):
            raise AppError(f"{spec.label}: Yes or No")
        return v.capitalize()
    if spec.kind == "choice":
        if v not in spec.options:
            raise AppError(f"{spec.label}: one of {', '.join(spec.options)}")
        return v
    if spec.kind == "phone":
        digits = re.sub(r"[^\d+]", "", v)
        if re.fullmatch(r"1800\d{6,7}", digits):  # toll-free
            return digits
        p = normalize_phone(digits)
        if not p:
            raise AppError(f"{spec.label}: a valid Indian phone number")
        return p
    if spec.kind == "hours":
        m = re.fullmatch(r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})", v)
        if not m:
            raise AppError(f"{spec.label}: HH:MM-HH:MM")
        a, b = m.groups()
        try:
            ok = _hhmm(a) < _hhmm(b)
        except ValueError:
            ok = False
        if not ok:
            raise AppError(f"{spec.label}: start must be before end")
        if key == "calling_window" and (_hhmm(a) < _hhmm(CALL_HOURS_MIN) or _hhmm(b) > _hhmm(CALL_HOURS_MAX)):
            raise AppError("Calling window must stay within 09:00-21:00")
        return f"{a}-{b}"
    if spec.kind == "int":
        if not v.isdigit() or not (spec.lo <= int(v) <= spec.hi):
            raise AppError(f"{spec.label}: a number from {spec.lo} to {spec.hi}")
        return v
    raise AppError(f"{spec.label}: unsupported")


async def get_or_create(session: AsyncSession, brand_id: uuid.UUID) -> BrandSettings:
    repo = TenantRepository(session, BrandSettings, brand_id)
    bs = await repo.first()
    if bs is None:
        bs = repo.add(
            BrandSettings(agent={}, voice={"engine": "mock"}, languages={"enabled": list(LANGUAGES)}, rates={})
        )
        await session.flush()
    return bs


def enabled_languages(brand: Brand, bs: BrandSettings | None) -> list[str]:
    enabled = [x for x in ((bs.languages or {}).get("enabled") if bs else None) or list(LANGUAGES) if x in LANGUAGES]
    return enabled or [brand.default_language]


def effective_agent_settings(brand: Brand, bs: BrandSettings | None, kit_settings: dict[str, str]) -> dict[str, str]:
    eff = {**kit_settings, **{k: str(v) for k, v in ((bs.agent if bs else None) or {}).items() if k in SPECS}}
    eff["brand_name"] = brand.name
    eff["default_language"] = "English" if brand.default_language == "en" else "Hinglish"
    eff["enabled_languages"] = ", ".join(LANGUAGES[x] for x in enabled_languages(brand, bs))
    return eff


def missing_settings(effective: dict[str, str]) -> list[str]:
    return [k for k in SPECS if str(effective.get(k, "")).strip().upper().startswith("ADD ") or not effective.get(k)]


def hold_days(effective: dict[str, str]) -> int:
    try:
        return max(1, min(7, int(effective.get("max_hold_days", "3"))))
    except ValueError:
        return 3


def retention_days(effective: dict[str, str]) -> int:
    try:
        return max(7, min(730, int(effective.get("retention_days") or 90)))
    except ValueError:
        return 90


def max_attempts(effective: dict[str, str]) -> int:
    try:
        return max(1, min(5, int(effective.get("max_delivery_attempts", "3"))))
    except ValueError:
        return 3
