"""Rule-based understanding for Hindi / Hinglish / English customer replies, driven by the agent kit.

Layers (cheap and predictable first; a small LLM can be added behind `understand()` later):
1. Safety detectors with priority (OTP/card, legal, abuse, do-not-call, human, emergency).
2. Intent matching against the kit's example phrases (fuzzy, transliteration-aware). The LAST clause wins when it
   matches clearly, so "nahi nahi, bhej do" means send (kit: language traps).
3. Slots: dates (tense-aware: "kal aaya tha" is the past), time preference, pincode, phone, house number, amounts.
4. Yes / no / "just listening" classification and emotion signals.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.agent.kit import Intent, Kit
from app.agent.text import canonical, has_devanagari, similar, skeleton, split_clauses, tokens

MIN_CONFIDENCE = 0.55
# The customer says the courier never really attempted (kit rule R08)
FAKE_ATTEMPT_INTENTS = {"I028", "I029", "I030", "I103", "I107"}
# Very common words carry little meaning on their own; they count a quarter in intent matching.
STOP = {
    "main",
    "men",
    "mein",
    "hun",
    "hon",
    "hai",
    "he",
    "ko",
    "ka",
    "ki",
    "ke",
    "se",
    "to",
    "toh",
    "bhi",
    "hi",
    "ye",
    "yeh",
    "vo",
    "voh",
    "the",
    "tha",
    "a",
    "an",
    "is",
    "i",
    "am",
    "my",
    "me",
    "please",
    "ji",
    "na",
    "ap",
    "aap",
    "mera",
    "meri",
    "kya",
    "and",
    "it",
    "this",
    "that",
    "par",
    "pe",
    "raha",
    "rahi",
    "ho",
    "hoga",
}


def _w(tok: str) -> float:
    return 0.25 if tok in STOP else 1.0


_WEEKDAYS = [
    (0, ("som", "monday", "mon")),
    (1, ("mangal", "tuesday", "tue")),
    (2, ("budh", "wednesday", "wed")),
    (3, ("guru", "brihas", "thursday", "thu")),
    (4, ("shukr", "friday", "fri")),
    (5, ("shani", "saturday", "sat")),
    (6, ("ravi", "itvar", "itwar", "sunday", "sun")),
]
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {
    m.lower(): i for i, m in enumerate(calendar.month_abbr) if m
}
_PAST = re.compile(r"\b(tha|thi|the|aaya tha|aya tha|gaya|gya|hua|hui|kiya|aaya|aya|came|was|yesterday|delivered)\b")
_EN_NUM = {
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "das": 10,
    "paanch": 5,
    "saat": 7,
}
_HINDI_NUMS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "bees": 20,
    "tees": 30,
    "chalis": 40,
    "pachas": 50,
    "sau": 100,
    "hazaar": 1000,
    "hazar": 1000,
}

YES = {
    "han",
    "haan",
    "ji",
    "yes",
    "yeah",
    "yep",
    "sahi",
    "theek",
    "ok",
    "bilkul",
    "correct",
    "right",
    "chalega",
    "done",
    "hanji",
    "zarur",
    "jarur",
    "sure",
    "confirm",
    "kar",
    "pakka",
}
NO = {"nahi", "no", "nope", "mat", "galat", "wrong", "na"}
YES_SK = {skeleton(w) for w in YES}
ANSWER_ONLY = {
    skeleton(w) for w in YES | NO | {"hai", "ji", "sir", "madam", "mam", "nahi", "haan", "please", "bhai", "to"}
}
NO_SK = {skeleton(w) for w in NO}
LISTENING_ONLY = {"han han", "hm", "hmm", "achha", "ok ok", "han han bolo", "ji ji", "acha", "achha achha"}

SAFETY: list[tuple[str, re.Pattern[str]]] = [
    ("I066", re.compile(r"\b(otp|cvv|card number|card no|upi pin|atm pin|password)\b")),
    ("I065", re.compile(r"\b(police|court|consumer|legal|lawyer|vakil|fir|media|news channel|injur|zakhmi)\b")),
    (
        "I063",
        re.compile(r"\b(bewakoof|bakwas band|chup kar|saala|sala|kamina|harami|chor|idiot|stupid|shut up|f\w*k)\b"),
    ),
    (
        "I064",
        re.compile(
            r"\b(call mat|phone mat|dobara call|dubara call|stop calling|dont call|do not call|number hata|"
            r"remove my number|dnd)\b"
        ),
    ),
    (
        "I062",
        re.compile(
            r"\b(insaan|insan|human|real person|manager|supervisor|senior|customer care|agent se|aadmi se|"
            r"kisi se baat)\b"
        ),
    ),
    ("I141", re.compile(r"\b(hospital|accident|emergency|icu|guzar gay|death|expired|maut)\b")),
]
ANGRY = re.compile(
    r"\b(kitni baar|har baar|teesri baar|pagal|bakwas|bekaar|faltu|worst|useless|ridiculous|naraz|"
    r"gussa|jhooth|jhuth|pareshan kar|fed up)\b"
)
# High-precision patterns for intents the phrase matcher confuses (found by the blind held-out sets).
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("I003", re.compile(r"\b(galat (number|jagah|insaan|aadmi|person)|wrong (number|person)|koi \w+ nahi rehta)\b")),
    (
        "I047",
        re.compile(
            r"\b(order (mera nahi|maine nahi kiya|kiya hi nahi)|maine (koi )?order (hi )?nahi|"
            r"not my order|didn'?t order|did not order|maine nahi kiya)\b"
        ),
    ),
    (
        "I033",
        re.compile(
            r"\b((parcel|order|saman|samaan)\b.*\b(mil gaya|le liya|aa gaya|received)|"
            r"already (received|got it|delivered)|le liya hai already)\b"
        ),
    ),
    (
        "I054",
        re.compile(
            r"\b(call (me )?(back|later|in the|tomorrow|in an hour)|baad mein call|baad me call|"
            r"(kal|shaam|subah|raat)\w* (ko |mein |me )?call (karna|karo|kijiye)|call (karna|karo) (kal|baad))\b"
        ),
    ),
]
HURRIED = re.compile(r"\b(jaldi|time nahi|short mein|quick|busy hoon|jaldi bolo)\b")
CONFUSED = re.compile(r"^(kya|what|huh|haan\?)$|\b(samajh nahi|samjha nahi|kya bol)\b")
SUSPICIOUS = re.compile(r"\b(fraud|scam|kaise maanu|proof|fake call)\b")
FAMILY = re.compile(
    r"\b(wife|husband|pati|patni|bhai|behen|bahan|papa|mummy|mummy|maa|beta|beti|bhabhi|chacha|"
    r"unki|unka|unke|uski|uska|his|her)\b"
)
SAD = re.compile(r"\b(dukh|ro raha|ro rahi|rona|guzar|tension mein)\b")


@dataclass
class Slots:
    day: date | None = None
    date_expression: str | None = None
    date_is_past: bool = False
    date_vague: str | None = None  # "next_week", "salary", "ek do din"
    time_pref: str | None = None
    pincode: str | None = None
    phone: str | None = None
    house_no: str | None = None
    landmark: str | None = None
    moved_city: str | None = None
    amount: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            k: (v.isoformat() if isinstance(v, date) else v) for k, v in self.__dict__.items() if v not in (None, False)
        }


@dataclass
class NLUResult:
    text: str
    intent: str | None
    confidence: float
    alternatives: list[tuple[str, float]] = field(default_factory=list)
    slots: Slots = field(default_factory=Slots)
    yes: bool = False
    no: bool = False
    listening_only: bool = False
    emotion: str | None = None
    language: str = "Hinglish"  # Hinglish | English
    safety: str | None = None
    fake_attempt: bool = False  # "nobody came" in ANY clause, even when another clause wins

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "confidence": round(self.confidence, 3),
            "alternatives": [(i, round(s, 3)) for i, s in self.alternatives],
            "slots": self.slots.as_dict(),
            "yes": self.yes,
            "no": self.no,
            "listening_only": self.listening_only,
            "emotion": self.emotion,
            "language": self.language,
            "safety": self.safety,
            "fake_attempt": self.fake_attempt,
        }


class IntentMatcher:
    def __init__(self, kit: Kit) -> None:
        self.entries: list[tuple[Intent, list[str], str]] = []
        for intent in kit.intents.values():
            for phrase in intent.phrases:
                if phrase.startswith("["):
                    continue  # events like [silence] are handled by the engine, not by text
                self.entries.append((intent, tokens(phrase), " ".join(tokens(phrase))))

    def score(self, utt: list[str]) -> list[tuple[str, float]]:
        if not utt:
            return []
        joined = " ".join(utt)
        utt_has_num = any(any(ch.isdigit() for ch in u) for u in utt)
        best: dict[str, float] = {}
        for intent, ptoks, pjoined in self.entries:
            if not ptoks:
                continue
            if not utt_has_num and any(any(ch.isdigit() for ch in p) for p in ptoks):
                continue
            hit = [p for p in ptoks if any(similar(p, u) for u in utt)]
            if not hit or all(p in STOP for p in hit):
                continue
            recall = sum(_w(p) for p in hit) / sum(_w(p) for p in ptoks)
            utt_hit = [u for u in utt if any(similar(p, u) for p in ptoks)]
            precision = min(1.0, sum(_w(u) for u in utt_hit) / max(0.25, sum(_w(u) for u in utt)))
            beta2 = 4.0  # weigh recall (phrase covered) more than precision (extra words are normal in speech)
            f = (1 + beta2) * precision * recall / (beta2 * precision + recall)
            if f" {pjoined} " in f" {joined} ":
                f = min(1.0, f + 0.25)
            if len(ptoks) == 1 and len(utt) > 3:
                f *= 0.8  # single-word phrases are weak evidence inside long sentences
            if f > best.get(intent.id, 0):
                best[intent.id] = f
        return sorted(best.items(), key=lambda kv: kv[1], reverse=True)


def _language(text: str, toks: list[str]) -> str:
    if has_devanagari(text):
        return "Hinglish"
    hinglish = {
        "hai",
        "nahi",
        "kal",
        "bhej",
        "han",
        "ji",
        "kar",
        "mein",
        "ko",
        "ka",
        "ki",
        "aap",
        "main",
        "hun",
        "tha",
        "chahiye",
        "theek",
        "do",
        "dena",
        "parso",
        "abhi",
        "kya",
        "bhai",
        "mat",
        "wala",
        "ghar",
        "karo",
        "bas",
        "kijiye",
        "dijiye",
        "hon",
        "raha",
        "rahi",
        "gaya",
        "liya",
        "lunga",
        "dunga",
        "mera",
        "meri",
        "unki",
        "unka",
        "voh",
        "yeh",
        "toh",
        "bhi",
        "aaya",
        "aya",
        "nhi",
        "bhejo",
        "bhejna",
        "lena",
    }
    hits = sum(1 for t in toks if t in hinglish)
    latin_words = len(toks)
    return "English" if latin_words >= 2 and hits == 0 else "Hinglish"


def _next_weekday(today: date, weekday: int) -> date:
    days = (weekday - today.weekday()) % 7
    return today + timedelta(days=days or 7)  # "somvaar" = next Monday, today excluded


def parse_date(text: str, today: date) -> tuple[date | None, str | None, bool, str | None]:
    """Returns (date, expression, is_past, vague). The last non-negated date mention wins."""
    c = canonical(text)
    toks = c.split()
    found: list[tuple[int, date | None, str, str | None]] = []  # (position, date, expression, vague)
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        negated = nxt in ("nahi", "mat", "not") or (i + 2 < len(toks) and toks[i + 2] in ("nahi", "mat"))
        if negated:
            continue
        sk = skeleton(t)
        d: date | None = None
        vague = None
        if sk in ("aj", "today", "abhi"):
            d = today
        elif sk in ("kal", "tomorov", "tomorow", "tomorrow", "tmrv", "tmr"):
            d = today + timedelta(days=1)
        elif sk in ("parso",) or (t == "day" and "after" in toks[i : i + 3]):
            d = today + timedelta(days=2)
        elif sk in ("narso", "tarso"):
            d = today + timedelta(days=3)
        elif t in ("next", "agle", "agla", "agli") and nxt in ("week", "hafte", "hafta", "mahine", "month"):
            vague = "next_week" if nxt in ("week", "hafte", "hafta") else "next_month"
        elif t in ("salary", "tankhwah"):
            vague = "salary"
        elif (t.isdigit() or t in _EN_NUM) and nxt in ("din", "days", "day"):
            d = today + timedelta(days=int(t) if t.isdigit() else _EN_NUM[t])
        elif (
            t.isdigit()
            and 1 <= int(t) <= 31
            and (
                nxt in ("tarikh", "date", "ko")
                or skeleton(nxt) in _MONTHS
                or nxt in _MONTHS
                or skeleton(nxt[:3]) in _MONTHS
            )
        ):
            day = int(t)
            month = _MONTHS.get(nxt) or _MONTHS.get(nxt[:3]) or None
            year = today.year
            m = month or today.month
            try:
                d = date(year, m, day)
                if d < today:
                    d = (
                        date(year + (1 if month else 0), m if month else (m % 12) + 1, day)
                        if month
                        else date(year + (m // 12), (m % 12) + 1, day)
                    )
            except ValueError:
                d = None
        else:
            for wd, keys in _WEEKDAYS:
                if any((t == k) if len(k) <= 3 else sk.startswith(skeleton(k)) for k in keys):
                    d = _next_weekday(today, wd)
                    break
        if d or vague:
            found.append((i, d, t, vague))
    if not found:
        if re.search(r"\b(ek do din|do char din|couple of days)\b", c):
            return None, "ek do din", False, "ek_do_din"
        return None, None, False, None
    pos, d, expr, vague = found[-1]
    is_past = bool(_PAST.search(" ".join(toks[pos : pos + 4]))) and expr in ("kal", "parso", "kl", "parson")
    return (None if is_past else d), expr, is_past, vague


def _number_words(text: str, kit: Kit) -> int | None:
    c = canonical(text)
    for spoken in sorted(kit.number_words, key=len, reverse=True):
        if spoken in c:
            try:
                return int(re.sub(r"\D", "", kit.number_words[spoken]))
            except ValueError:
                return None
    return None


def extract_slots(text: str, kit: Kit, today: date) -> Slots:
    s = Slots()
    s.day, s.date_expression, s.date_is_past, s.date_vague = parse_date(text, today)
    c = canonical(text)
    digits_only = re.sub(r"[\s-]", "", c)
    m = re.search(r"(?<!\d)(?:91)?([6-9]\d{9}|5\d{9})(?!\d)", digits_only)
    if m:
        s.phone = m.group(1)
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", c)
    if m and m.group(1) != s.phone:
        s.pincode = m.group(1)
    m = re.search(
        r"\b(?:flat|house|makaan|makan|ghar|room|plot|h|no|number|nambar)\s*(?:no|number|nambar)?\s*(?:is\s+|hai\s+)?"
        r"([a-z]?\d{1,4}[a-z]?(?:\s*(?:slash|/)\s*\d+)?)\b",
        c,
    )
    if m:
        s.house_no = m.group(1).replace(" slash ", "/")
    elif re.fullmatch(r"\s*\d{1,4}[a-z]?\s*", c):
        s.house_no = c.strip()
    for word, slot in (
        ("subah", "morning"),
        ("morning", "morning"),
        ("dopahar", "afternoon"),
        ("afternoon", "afternoon"),
        ("shaam", "evening"),
        ("evening", "evening"),
        ("raat", "night"),
    ):
        if re.search(rf"\b{word}\b", c):
            s.time_pref = slot
    m = re.search(r"\b(\d{1,2})\s*(?:baje|bje|pm|am|o clock)\s*(?:ke)?\s*(baad|after)?", c)
    if m:
        s.time_pref = f"after {m.group(1)}" if m.group(2) else f"around {m.group(1)}"
    m = re.search(r"\bafter\s+(\d{1,2})\s*(pm|am)?\b", c)
    if m:
        s.time_pref = f"after {m.group(1)}{m.group(2) or ''}"
    s.amount = _number_words(text, kit)
    if not s.phone and (digits := spoken_digits(c)) and len(digits) >= 10:
        s.phone = digits[-10:]
    if not s.house_no:
        m = re.search(r"\b(?:flat|house|makaan|makan|ghar|room|plot)\s*(?:no|number|nambar)?\s*([a-z ]+)$", c)
        if m:
            spoken = m.group(1).strip()
            if spoken in kit.number_words:
                s.house_no = re.sub(r"\D", "", kit.number_words[spoken]) or None
    m = re.search(
        r"([a-z0-9 ]{3,40}?)\s+(?:ke paas|ke pas|ke saamne|ke samne|ke peeche|ke piche|ke bagal|near|opposite)\b", c
    )
    if m:
        s.landmark = m.group(0).strip()
    m = re.search(
        r"\b(?:ab|abhi|main)\s+(?:main\s+|toh\s+|to\s+)?([a-z]{4,})\s+(?:mein|me|men)\s+(?:hoon|hun|hu|rehta|rehti)", c
    ) or re.search(r"\b([a-z]{4,})\s+(?:shift|moved|move ho|chala gaya|chali gayi|aa gaya|aa gayi)", c)
    if m and m.group(1) not in {"ghar", "office", "bahar", "kaam", "meeting", "hospital", "gaon", "shehar", "dukaan"}:
        s.moved_city = m.group(1)
    return s


_DIGIT_WORDS = {
    "zero": "0",
    "oh": "0",
    "shunya": "0",
    "one": "1",
    "ek": "1",
    "two": "2",
    "do": "2",
    "three": "3",
    "teen": "3",
    "four": "4",
    "char": "4",
    "chaar": "4",
    "five": "5",
    "paanch": "5",
    "panch": "5",
    "six": "6",
    "chhe": "6",
    "seven": "7",
    "saat": "7",
    "eight": "8",
    "aath": "8",
    "nine": "9",
    "nau": "9",
}


def spoken_digits(c: str) -> str:
    """'nine eight double seven triple zero' -> '9877000'. Only counts a run of digit words / digits."""
    out: list[str] = []
    rep_n = 1
    for t in c.split():
        if t in ("double", "triple"):
            rep_n = 2 if t == "double" else 3
            continue
        if t in _DIGIT_WORDS:
            out.append(_DIGIT_WORDS[t] * rep_n)
        elif t.isdigit():
            out.append(t * rep_n if len(t) == 1 else t)
        elif out and t not in ("aur", "and"):
            if len("".join(out)) >= 10:
                break
            out = []
        rep_n = 1
    return "".join(out)


def classify_yes_no(text: str) -> tuple[bool, bool, bool]:
    """(yes, no, listening_only)."""
    toks = tokens(text)
    joined = " ".join(toks)
    if joined in {skeleton(x) for x in LISTENING_ONLY} or joined in LISTENING_ONLY:
        return False, False, True
    clauses = split_clauses(text)
    last = tokens(clauses[-1]) if clauses else toks
    neg = any(t in NO_SK for t in last) and not re.search(
        r"\b(nahi nahi|no no)\b", canonical(clauses[-1]) if clauses else ""
    )
    pos = any(t in YES_SK for t in last) or bool(
        re.search(r"\b(bhej do|kar do|kar dijiye|bhej dijiye|laga do)\b", canonical(clauses[-1] if clauses else text))
    )
    if neg and pos:
        # "nahi nahi, bhej do": last clause decides; within one clause negation wins ("theek nahi")
        return False, True, False
    return pos and not neg, neg, False


def _emotion(c: str) -> str | None:
    if SAD.search(c):
        return "Sad"
    if ANGRY.search(c):
        return "Angry"
    if SUSPICIOUS.search(c):
        return "Suspicious"
    if HURRIED.search(c):
        return "Hurried"
    if CONFUSED.search(c):
        return "Confused"
    return None


class NLU:
    def __init__(self, kit: Kit) -> None:
        self.kit = kit
        self.matcher = IntentMatcher(kit)

    def understand(self, text: str, today: date) -> NLUResult:
        c = canonical(text)
        toks = tokens(text)
        res = NLUResult(text=text, intent=None, confidence=0.0, language=_language(text, toks))
        res.slots = extract_slots(text, self.kit, today)
        res.yes, res.no, res.listening_only = classify_yes_no(text)
        res.emotion = _emotion(c)
        if not toks:
            return res
        if re.search(r"\botp\b", c) and re.search(r"\b(le liya|le gaya|maang|maanga|liya|took|asked for)\b", c):
            res.safety, res.intent, res.confidence = "I104", "I104", 1.0
            return res
        last_clause = split_clauses(text)[-1].lower() if text.strip() else c
        raw = re.sub(r"[^\w\s']", " ", text.lower())
        for intent_id, rx in PATTERNS:
            if (rx.search(c) or rx.search(raw)) and not (
                intent_id == "I033" and re.search(r"\b(nahi mila|not received|nahi aaya)\b", c)
            ):
                res.intent, res.confidence = intent_id, 0.9
                return res
        if re.search(r"\b(exchange|replace|replacement|badalna|badal do)\b", c):
            res.intent, res.confidence = "I051", 0.9  # exchange: human team (kit)
            return res
        if re.search(r"\breason (mat|nahi|na)\b|\bwajah (mat|nahi)\b|\bmat poocho\b|\bmat poochna\b", c) or (
            re.search(r"\bcancel\s*(kar|karo|kardo|kar do|krdo|kijiye|it|the order)\b|\bcancel\b$", last_clause)
            and not re.search(r"\b(mat|nahi|don't|dont|not)\b", last_clause)
        ):
            res.intent, res.confidence = "I043", 0.9  # explicit cancel in the last_clause clause wins
            return res
        if (
            FAMILY.search(c)
            and re.search(
                r"\b(ghar pe nahi|ghar par nahi|bahar|nahi hai|nahi hain|available nahi|"
                r"not home|not available|so rahe|so rahi)\b",
                c,
            )
            and not re.search(r"\b(le lega|le legi|le lenge|le lunga|le lungi|receive)\b", c)
        ):
            res.intent, res.confidence = "I004", 0.85  # family member: customer not available
            return res
        for intent_id, rx in SAFETY:
            if rx.search(c):
                if intent_id == "I066" and re.search(r"\botp nahi aaya\b", c):
                    continue  # kit trap: "OTP nahi aaya" is a question, not someone reading an OTP
                res.safety, res.intent, res.confidence = intent_id, intent_id, 1.0
                return res
        if re.search(r"\bcancel (mat|nahi) (karna|karo|kijiye)\b", c):
            res.intent, res.confidence = "I124", 0.9  # wants to keep the order
            return res
        full = self.matcher.score(toks)
        clauses = split_clauses(text)
        last = self.matcher.score(tokens(clauses[-1])) if len(clauses) > 1 else []
        ranked = full
        if last and last[0][1] >= MIN_CONFIDENCE:
            # last clause wins when it is clear on its own ("haan... nahi chahiye" -> not wanted)
            ranked = last + [x for x in full if x[0] != last[0][0]]
        clause_hits = [self.matcher.score(tokens(cl))[:1] for cl in clauses] if len(clauses) > 1 else []
        cats = {self.kit.intents[h[0][0]].category: h[0] for h in clause_hits if h and h[0][1] >= MIN_CONFIDENCE}
        # "koi aaya hi nahi, kal bhej do": the delivery request wins, but the dispute must not be lost
        res.fake_attempt = any(h and h[0][0] in FAKE_ATTEMPT_INTENTS and h[0][1] >= MIN_CONFIDENCE for h in clause_hits)
        if len(cats) > 1:
            for cat in ("Address and phone", "Payment"):
                if cat in cats:
                    ranked = [cats[cat]] + [x for x in ranked if x[0] != cats[cat][0]]
                    break
        if ranked:
            res.intent, res.confidence = ranked[0]
            res.alternatives = ranked[1:4]
            if res.confidence < MIN_CONFIDENCE:
                res.intent = None
        if res.intent and (res.yes or res.no) and set(toks) <= ANSWER_ONLY and self.kit.intents[res.intent].outcome:
            # A bare "no" / "sahi hai" must not borrow an outcome from a longer phrase ("no cash", "address sahi hai")
            res.intent, res.confidence = None, 0.0
        if res.intent is None and re.search(r"\b(robot|machine|bot|ai hai|ai ho|computer)\b", c):
            res.intent, res.confidence = "I006", 0.8  # "are you a robot?": answer honestly (kit rule 4)
        if res.intent is None and SUSPICIOUS.search(c):
            res.intent, res.confidence = "I007", 0.8
        if (res.intent is None or res.confidence < 0.6) and FAMILY.search(c) and not res.slots.day:
            res.intent, res.confidence = "I004", 0.7  # someone else answered (wife, brother, mother...)
        if res.listening_only:
            res.intent, res.confidence = "I129", 0.9
        return res
