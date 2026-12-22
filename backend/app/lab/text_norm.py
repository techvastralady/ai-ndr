"""Transcript normalisation for Hindi, Gujarati and English (and code-switched mixes).

Two forms are kept: the raw transcript as typed, and a normalised form used for de-duplication and for
WER/CER scoring later (Phase 5). Normalisation is deliberately conservative: it never transliterates.
"""

import re
import unicodedata

_INDIC_DIGITS = str.maketrans("०१२३४५६७८९૦૧૨૩૪૫૬૭૮૯", "01234567890123456789")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"))
_PUNCT = re.compile(r"[\u0964\u0965.,!?;:\"'“”‘’()\[\]{}<>/\\|@#$%^&*_+=~`…-]+")
_SPACES = re.compile(r"\s+")

SCRIPTS = {
    "devanagari": re.compile(r"[\u0900-\u097f]"),
    "gujarati": re.compile(r"[\u0a80-\u0aff]"),
    "latin": re.compile(r"[A-Za-z]"),
}


def normalize_transcript(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = t.translate(_INDIC_DIGITS).translate(_ZERO_WIDTH)
    t = _PUNCT.sub(" ", t)
    t = "".join(ch.lower() if ch.isascii() else ch for ch in t)
    return _SPACES.sub(" ", t).strip()


def scripts_used(text: str) -> set[str]:
    return {name for name, rx in SCRIPTS.items() if rx.search(text)}


def is_code_switched(text: str) -> bool:
    """True when Latin script is mixed with an Indic script (e.g. "कल deliver कर देना")."""
    s = scripts_used(text)
    return "latin" in s and bool(s & {"devanagari", "gujarati"})


def script_matches_language(text: str, language: str) -> bool:
    """Loose sanity check: Gujarati text should contain Gujarati or Latin (romanised) script, etc."""
    s = scripts_used(text)
    if not s:
        return False
    expected = {"hi": {"devanagari", "latin"}, "gu": {"gujarati", "latin"}, "en": {"latin"}}.get(language)
    return expected is None or bool(s & expected)
