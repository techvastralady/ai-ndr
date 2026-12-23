"""Text helpers for Hindi / Hinglish / English understanding.

Speech recognisers often write Hindi in Devanagari, while the kit's phrases are romanised Hinglish. We map both to a
common "skeleton": Devanagari is transliterated, Hinglish spelling variants are unified (nahin/nai -> nahi), and
long vowels are shortened (haan -> han, aaj -> aj) so "kal bhejo" and "कल भेजो" look the same.
"""

import re
import unicodedata

_CONS = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
    "क़": "q",
    "ख़": "kh",
    "ग़": "g",
    "ज़": "z",
    "ड़": "r",
    "ढ़": "rh",
    "फ़": "f",
}
_VOWELS = {
    "अ": "a",
    "आ": "aa",
    "इ": "i",
    "ई": "ee",
    "उ": "u",
    "ऊ": "oo",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ऋ": "ri",
    "ऑ": "o",
}
_MATRAS = {
    "ा": "aa",
    "ि": "i",
    "ी": "ee",
    "ु": "u",
    "ू": "oo",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ृ": "ri",
    "ॉ": "o",
}
_NASAL = {"ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA = "्"
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def transliterate(text: str) -> str:
    """Approximate Devanagari -> Hinglish romanisation (good enough for matching, not for display)."""
    text = unicodedata.normalize("NFC", text).translate(_DIGITS)
    out: list[str] = []
    chars = list(text)
    i = 0
    word_start = True  # first letter of a word keeps its inherent vowel (na-hi, pa-ta)
    while i < len(chars):
        ch = chars[i]
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if nxt == "\u093c" and ch + nxt in _CONS:  # nukta
            ch, nxt = ch + nxt, chars[i + 2] if i + 2 < len(chars) else ""
            i += 1
        if ch in _CONS:
            out.append(_CONS[ch])
            if nxt in _MATRAS:
                out.append(_MATRAS[nxt])
                i += 1
            elif nxt == _VIRAMA:
                i += 1
            elif nxt and (nxt in _CONS or nxt in _NASAL):
                # schwa: keep the inherent 'a' unless the word clearly continues with a vowelled consonant
                after = chars[i + 2] if i + 2 < len(chars) else ""
                if word_start or nxt in _NASAL or after not in _MATRAS:
                    out.append("a")
            # word-final consonant: no inherent 'a' (कल -> kal)
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in _NASAL:
            out.append(_NASAL[ch])
        elif ch in ("।", "॥"):
            out.append(".")
        else:
            out.append(ch)
        word_start = not (ch in _CONS or ch in _VOWELS or ch in _MATRAS or ch in _NASAL or ch == _VIRAMA)
        i += 1
    return "".join(out)


# Spelling variants -> canonical form (applied after lowercasing / transliteration, before vowel shortening).
_VARIANTS = {
    "nahin": "nahi",
    "nai": "nahi",
    "nhi": "nahi",
    "nahee": "nahi",
    "nahii": "nahi",
    "nehi": "nahi",
    "haan": "haan",
    "han": "haan",
    "ha": "haan",
    "haa": "haan",
    "haanji": "haan ji",
    "hanji": "haan ji",
    "thik": "theek",
    "tik": "theek",
    "theekh": "theek",
    "achha": "achha",
    "acha": "achha",
    "accha": "achha",
    "chaiye": "chahiye",
    "chahie": "chahiye",
    "chaahiye": "chahiye",
    "kro": "karo",
    "kr": "kar",
    "krdo": "kar do",
    "parson": "parso",
    "parsoon": "parso",
    "parsho": "parso",
    "kl": "kal",
    "aj": "aaj",
    "abi": "abhi",
    "mai": "main",
    "mein": "mein",
    "me": "mein",
    "hai": "hai",
    "he": "hai",
    "h": "hai",
    "bhejdo": "bhej do",
    "bhejiye": "bhejo",
    "bhejna": "bhejna",
    "bhejiyega": "bhejo",
    "plz": "please",
    "pls": "please",
    "okay": "ok",
    # English words as a Hindi speech recogniser writes them in Devanagari (seen in real NDR calls, 2026-12-23)
    "yas": "yes",
    "yess": "yes",
    "oke": "ok",
    "okey": "ok",
    "oky": "ok",
    "rong": "wrong",
    "raang": "wrong",
    "nanbar": "number",
    "nambar": "number",
    "numbar": "number",
    "prodakt": "product",
    "prodakta": "product",
    "parsal": "parcel",
    "kensal": "cancel",
    "kainsal": "cancel",
    "kainsil": "cancel",
    "richejul": "reschedule",
    "rishedul": "reschedule",
    "rishejul": "reschedule",
    "reshedul": "reschedule",
    "riskejul": "reschedule",
    "reskejul": "reschedule",
    "rischejul": "reschedule",
    "riskejool": "reschedule",
    "oki": "ok",
    "okee": "ok",
    "gee": "gayi",
    "gai": "gayi",
    "okk": "ok",
    "k": "ok",
    "sham": "shaam",
    "subha": "subah",
    "dopeher": "dopahar",
    "tareekh": "tarikh",
    "tarik": "tarikh",
    "taarikh": "tarikh",
    "shanivar": "shanivaar",
    "somvar": "somvaar",
    "sunday": "sunday",
    "itvaar": "ravivaar",
    "itwar": "ravivaar",
    "raviwar": "ravivaar",
}

_TOKEN = re.compile(r"[a-z0-9]+")


def canonical(text: str) -> str:
    """Lowercase, transliterate, unify spelling variants; keeps word boundaries."""
    t = transliterate(text) if _DEVANAGARI.search(text) else text
    t = t.lower().replace("'", "")
    words = [_VARIANTS.get(w, w) for w in _TOKEN.findall(t)]
    return " ".join(" ".join(words).split())


def skeleton(word: str) -> str:
    """Shorter spelling key: long vowels shortened, common romanisation doubles removed."""
    w = word
    for a, b in (
        ("aa", "a"),
        ("ee", "i"),
        ("oo", "u"),
        ("ii", "i"),
        ("uu", "u"),
        ("w", "v"),
        ("ph", "f"),
        ("z", "j"),
        ("q", "k"),
    ):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


# Variants that only become equal after skeleton()
_POST = {"nahin": "nahi", "nhin": "nahi", "nai": "nahi", "nhi": "nahi", "chahie": "chahiye", "chaie": "chahiye"}


def tokens(text: str) -> list[str]:
    out = []
    for w in canonical(text).split():
        k = skeleton(w)
        out.append(_POST.get(k, k))
    if out and all(t == "ni" for t in out):  # "नई" alone (or "नई नई") is "nahi"; inside a sentence it can mean "new"
        out = ["nahi"] * len(out)
    return out


def has_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI.search(text))


def edit_distance_le1(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            diff += 1
            if diff > 1:
                return False
            if len(a) == len(b):
                i += 1
            j += 1
        else:
            i += 1
            j += 1
    return diff + (len(b) - j) + (len(a) - i) <= 1


def similar(p: str, u: str) -> bool:
    """Token similarity used by the intent matcher."""
    if p == u:
        return True
    if len(p) >= 4 and len(u) >= 4 and (u.startswith(p[:4]) and p.startswith(u[:4])):
        return True  # bhej / bhejo / bhejna
    return len(p) >= 4 and edit_distance_le1(p, u)


def split_clauses(text: str) -> list[str]:
    """Split on punctuation and contrast words; the last clause usually carries the final decision."""
    t = transliterate(text) if has_devanagari(text) else text
    pieces = re.split(r"[,;.!?|]+|\.\.\.|\u2026", t)
    out: list[str] = []
    for piece in pieces:
        c = canonical(piece)
        out.extend(
            x.strip() for x in re.split(r" (?:par|lekin|magar|but|phir bhi|then|aur ab|ab) ", f" {c} ") if x.strip()
        )
    return out or [canonical(text)]
