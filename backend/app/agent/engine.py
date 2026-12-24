"""Deterministic NDR call engine built on the owner's agent kit.

The kit decides WHAT to say (reason questions, intent replies, outcomes, tools); this engine decides WHEN, using the
kit's call steps (identity -> reason -> listen -> solve -> confirm -> save -> close) and decision rules R06-R24.
It never says something is saved unless the save tool succeeded (rule R23 / call step 6).
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from app.agent.kit import Kit
from app.agent.nlu import FAKE_ATTEMPT_INTENTS, NLU, NLUResult
from app.agent.tools import ToolCall, ToolExecutor, ToolResult

MAX_TURNS = 16  # ~4 minutes of conversation (R24)
DELIVERY_OUTCOMES = {
    "REATTEMPT_CONFIRMED",
    "RESCHEDULED",
    "REATTEMPT_ADDRESS_UPDATED",
    "REATTEMPT_PHONE_UPDATED",
    "SELF_PICKUP",
    "PREPAID_LINK_SENT",
}
INTENT_REASON = {  # real reason heard from the customer (actual_reason_code)
    "I015": "N01",
    "I018": "N01",
    "I017": "N14",
    "I026": "N02",
    "I027": "N02",
    "I021": "N03",
    "I094": "N03",
    "I095": "N03",
    "I096": "N03",
    "I098": "N03",
    "I022": "N04",
    "I024": "N04",
    "I035": "N06",
    "I036": "N06",
    "I115": "N06",
    "I011": "N07",
    "I012": "N07",
    "I081": "N07",
    "I049": "N10",
    "I019": "N13",
    "I028": "N15",
    "I029": "N15",
    "I034": "N15",
    "I103": "N15",
    "I107": "N15",
}
TRANSFER_REASON = {
    "I023": "different_pincode",
    "I031": "complaint",
    "I032": "complaint",
    "I040": "payment_dispute",
    "I051": "exchange",
    "I061": "language",
    "I062": "customer_asked",
    "I063": "complaint",
    "I065": "legal",
    "I072": "unknown_question",
    "I079": "customer_asked",
    "I101": "complaint",
    "I104": "complaint",
    "I105": "complaint",
    "I108": "complaint",
    "I109": "damaged_or_lost",
    "I113": "payment_dispute",
    "I114": "payment_dispute",
    "I125": "exchange",
    "I127": "complaint",
    "I128": "complaint",
    "I142": "customer_asked",
    "I145": "unknown_question",
    "I148": "unknown_question",
}
EN_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


@dataclass
class CallContext:
    awb: str
    customer_name: str
    ndr_reason_code: str = "N00"
    product_name: str = ""
    payment_mode: str = "COD"  # COD | Prepaid
    amount: int = 0
    amount_words: str = ""
    address_short: str = ""
    pincode: str = ""
    city: str = ""
    courier_name: str = ""
    attempt_count: int = 1
    max_attempts: int = 3
    earliest_date: date = None  # type: ignore[assignment]  # filled in __post_init__
    latest_date: date = None  # type: ignore[assignment]
    language: str = "Hinglish"
    broken_promises: int = 0
    cancelled_cod_orders: int = 0
    today: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        self.earliest_date = self.earliest_date or self.today + timedelta(days=1)
        self.latest_date = self.latest_date or self.today + timedelta(days=4)


def reattempt_window(today: date, hold_days: int = 3, *, sunday_delivery: bool = False) -> tuple[date, date]:
    """Earliest and latest re-attempt dates. Couriers count the window in WORKING days ("re-attempt only within the
    next 3 working days", Delhivery's own bot, real calls 2026-12-23): Sundays do not count unless the brand delivers
    on Sundays. Earliest is tomorrow (a Sunday is moved by rule R18 when the date is offered)."""
    latest, left = today, max(1, hold_days)
    while left:
        latest += timedelta(days=1)
        if sunday_delivery or latest.weekday() != 6:
            left -= 1
    return today + timedelta(days=1), latest


@dataclass
class Facts:
    identity_confirmed: bool = False
    requested_date: date | None = None
    time_pref: str | None = None
    receiver_name: str | None = None
    fake_attempt: bool = False
    address: dict[str, str] = field(default_factory=dict)
    new_phone: str | None = None
    outcome: str | None = None
    actual_reason: str | None = None
    cancel_reason_asked: bool = False
    offers_made: int = 0
    emotion: str = "Calm"
    angry_streak: int = 0
    unclear_streak: int = 0
    silence_count: int = 0
    abuse_count: int = 0
    last_attempt_request: bool = False
    callback_time: str | None = None
    transfer_reason: str | None = None
    suspicious: bool = False
    next_week: bool = False


@dataclass
class AgentTurn:
    say: str
    state: str
    pending: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    nlu: dict[str, Any] | None = None
    done: bool = False
    outcome: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "say": self.say,
            "state": self.state,
            "pending": self.pending,
            "done": self.done,
            "outcome": self.outcome,
            "tool_calls": [t.as_dict() for t in self.tool_calls],
            "nlu": self.nlu,
        }


def spoken_date(d: date, lang: str) -> str:
    return f"{d.day} {EN_MONTHS[d.month - 1]}" if lang == "English" else f"{d.day} {EN_MONTHS[d.month - 1]}"


def phone_in_pairs(p: str) -> str:
    return " ".join(p[i : i + 2] for i in range(0, len(p), 2))


class DialogEngine:
    def __init__(
        self,
        kit: Kit,
        ctx: CallContext,
        tools: ToolExecutor,
        *,
        settings: dict[str, str] | None = None,
        now: datetime | None = None,
        identity_confirmed: bool = False,
        nlu: NLU | None = None,
    ) -> None:
        self.kit, self.ctx, self.tools = kit, ctx, tools
        self.settings = {**kit.settings, **(settings or {})}
        self.now = now or datetime.combine(ctx.today, time(12, 0))
        self.nlu = nlu or NLU(kit)
        self.lang = "English" if ctx.language == "English" else "Hinglish"
        self.facts = Facts(identity_confirmed=identity_confirmed, actual_reason=ctx.ndr_reason_code)
        self.state = "S1_IDENTITY"
        self.pending: str | None = "identity"
        self.turns = 0
        self.done = False
        self.transcript: list[dict[str, str]] = []
        self._calls: list[ToolCall] = []
        self.all_calls: list[ToolCall] = []  # every tool call of the session, for apply_call_result()

    # ------------------------------------------------------------------ helpers
    def _s(self, key: str, default: str = "") -> str:
        v = self.settings.get(key, default)
        return "" if v is None or v.startswith("ADD ") else v

    def _fill(self, text: str) -> str:
        c, f = self.ctx, self.facts
        values = {
            "customer_name": c.customer_name,
            "agent_name": self._s("agent_name", "Riya"),
            "brand_name": self._s("brand_name"),
            # never "your ___ order": fall back to the brand's name when the order has no item names
            "product_name": c.product_name or self._s("brand_name") or ("order" if self.lang == "English" else "saman"),
            "payment_mode": c.payment_mode,
            "amount_words": c.amount_words
            or (f"{c.amount} {'rupees' if self.lang == 'English' else 'rupaye'}" if c.amount else ""),
            "address_short": c.address_short,
            "earliest_date": spoken_date(c.earliest_date, self.lang) if c.earliest_date else "",
            "latest_date": spoken_date(c.latest_date, self.lang) if c.latest_date else "",
            "requested_date": spoken_date(f.requested_date, self.lang) if f.requested_date else "",
            "support_number": self._s("support_number"),
            "return_policy": self._s("return_policy"),
            "refund_policy": self._s("refund_policy"),
            "upi_line": (
                "Aap rider ko UPI se bhi pay kar sakte hain."
                if self._s("upi_on_delivery") == "Yes"
                else "Rider sirf cash leta hai."
            )
            if self.lang != "English"
            else (
                "You can also pay the rider by UPI."
                if self._s("upi_on_delivery") == "Yes"
                else "The rider accepts cash only."
            ),
            "offer_line": (
                "Abhi mere paas koi discount nahi hai."
                if self.lang != "English"
                else "I don't have a discount right now."
            )
            if self._s("prepaid_offer") in ("", "NONE")
            else self._s("prepaid_offer"),
            "open_box_line": (
                "Payment se pehle parcel khol nahi sakte."
                if self._s("open_box_allowed") != "Yes"
                else "Haan, aap rider ke saamne parcel khol kar dekh sakte hain."
            ),
            "sunday_delivery_line": "ho sakti hai" if self._s("sunday_delivery") == "Yes" else "nahi hoti",
            "recording_line": "Ji, quality ke liye call record hoti hai."
            if self._s("call_recording") == "Yes"
            else "Nahi, yeh call record nahi ho rahi.",
            "cancel_charge_line": self._s("cancel_charge") or "Iski jaankari team degi.",
        }

        def sub(m: re.Match[str]) -> str:
            return values.get(m.group(1)) or "\x00"

        filled = re.sub(r"\{\{(\w+)\}\}", sub, text)
        # Never read a placeholder or a blank value aloud: drop sentences that could not be filled.
        sentences = re.split(r"(?<=[.?!])\s+", filled)
        return " ".join(s for s in sentences if "\x00" not in s and s.strip()).strip()

    def _reply(self, intent_id: str) -> str:
        i = self.kit.intents[intent_id]
        text = i.reply_english if self.lang == "English" and i.reply_english else i.reply_hinglish
        return self._fill(text)

    def _say(self, hinglish: str, english: str) -> str:
        return self._fill(english if self.lang == "English" else hinglish)

    def _tool(self, name: str, **args: Any) -> ToolResult:
        args = {"awb": self.ctx.awb, **{k: v for k, v in args.items() if v is not None}}
        res = self.tools.call(name, args)
        self._calls.append(ToolCall(name, args, res))
        self.all_calls.append(self._calls[-1])
        return res

    def _turn(self, say: str, nlu: NLUResult | None = None) -> AgentTurn:
        calls, self._calls = self._calls, []
        say = re.sub(r"([.?!])(?=[A-Z])", r"\1 ", say)
        self.transcript.append({"speaker": "agent", "text": say})
        return AgentTurn(
            say=say,
            state=self.state,
            pending=self.pending,
            tool_calls=calls,
            nlu=nlu.as_dict() if nlu else None,
            done=self.done,
            outcome=self.facts.outcome,
        )

    def _in_human_hours(self) -> bool:
        hours = self._s("human_hours", "10:00-19:00")
        try:
            a, b = (datetime.strptime(x.strip(), "%H:%M").time() for x in hours.split("-"))
        except ValueError:
            return True
        return a <= self.now.time() < b

    # ------------------------------------------------------------------ call steps
    def start(self) -> AgentTurn:
        """STEP 1 (identity), or straight to the reason when identity is already confirmed."""
        if self.ctx.broken_promises >= 2:  # R06
            return self._transfer(
                "complaint",
                self._say(
                    "Pichhli baar ke vaade poore nahi hue, iske liye maafi. "
                    "Main aapko seedha team se connect karti hoon.",
                    "Sorry that earlier promises were not kept. I'll connect you to our team directly.",
                ),
            )
        if self.facts.identity_confirmed:
            return self._ask_reason(None)
        agent = self._s("agent_name", "Riya")
        brand = self._s("brand_name")
        brand_part_hi = f"{brand} ki " if brand else ""
        brand_part_en = f"calling for {brand}" if brand else "an AI assistant"
        say = (
            f"Hello, I'm {agent}, {brand_part_en}. Am I speaking with {self.ctx.customer_name}?"
            if self.lang == "English"
            else f"Namaste, main {agent}, {brand_part_hi}AI assistant bol rahi hoon. "
            f"Kya meri baat {self.ctx.customer_name} ji se ho rahi hai?"
        )
        return self._turn(say)

    def _ask_reason(self, nlu: NLUResult | None) -> AgentTurn:
        self.facts.identity_confirmed = True
        self.state, self.pending = "S3_LISTEN", "reason"
        r = self.kit.reasons.get(self.ctx.ndr_reason_code) or self.kit.reasons["N00"]
        if self.ctx.ndr_reason_code == "N16":
            return self._transfer(
                "damaged_or_lost",
                self._fill(r.question_english if self.lang == "English" else r.question_hinglish),
                nlu,
            )
        q = r.question_english if self.lang == "English" else r.question_hinglish
        if self.ctx.attempt_count >= self.ctx.max_attempts:  # R07: promise only a request
            self.facts.last_attempt_request = True
        return self._turn(self._fill(q), nlu)

    def turn(self, text: str) -> AgentTurn:
        if self.done:
            return self._turn("", None)
        self.turns += 1
        self.transcript.append({"speaker": "customer", "text": text})
        if not text.strip():
            return self._silence()
        nlu = self.nlu.understand(text, self.ctx.today)
        words = set(re.findall(r"[a-z']+", text.lower()))
        english_cues = len(
            words
            & {
                "the",
                "is",
                "i",
                "please",
                "can",
                "will",
                "my",
                "it",
                "you",
                "not",
                "am",
                "are",
                "should",
                "would",
                "could",
                "tomorrow",
                "deliver",
                "want",
                "don't",
                "yes",
                "no",
                "i'm",
                "me",
                "in",
                "a",
                "at",
                "on",
                "this",
                "that",
                "of",
                "to",
                "call",
            }
        )
        if nlu.language == "English" and len(text.split()) >= 3 and english_cues >= 2:
            self.lang = "English"
        elif nlu.language == "Hinglish" and self.lang == "English" and len(text.split()) >= 3 and english_cues == 0:
            self.lang = "Hinglish"
        self._track_emotion(nlu)
        if self.turns >= MAX_TURNS:  # R24
            return self._callback(
                self._say(
                    "Main aapka zyada time nahi lungi. Team aapko jaldi call karegi.",
                    "I won't take more of your time. Our team will call you back soon.",
                ),
                nlu,
                when="tomorrow",
            )
        if (handled := self._global(nlu)) is not None:
            return handled
        if self.state == "S1_IDENTITY":
            return self._identity(nlu)
        if self.pending:
            if (handled := self._answer_pending(nlu)) is not None:
                return handled
        return self._route(nlu)

    # ------------------------------------------------------------------ always-on rules
    def _track_emotion(self, nlu: NLUResult) -> None:
        if nlu.emotion:
            self.facts.emotion = nlu.emotion
        self.facts.angry_streak = self.facts.angry_streak + 1 if nlu.emotion == "Angry" else 0

    def _silence(self) -> AgentTurn:
        self.facts.silence_count += 1
        if self.facts.silence_count >= 2:
            return self._save_and_close(
                "NO_RESPONSE",
                None,
                closing=self._say(
                    "Main baad mein call karti hoon. Dhanyavaad.", "I'll call you back later. Thank you."
                ),
            )
        return self._turn(self._reply("I056"))

    def _global(self, nlu: NLUResult) -> AgentTurn | None:
        i = nlu.intent
        if i == "I065":  # R22 legal / police / media
            return self._transfer("legal", self._reply("I065"), nlu)
        if i == "I063":
            self.facts.abuse_count += 1
            self.facts.emotion = "Abusive"
            if self.facts.abuse_count >= 2:
                return self._transfer("complaint", self._reply("I063"), nlu)
            return self._turn(
                self._say(
                    "Main madad karna chahti hoon. Kripya shaanti se baat kijiye.",
                    "I want to help. Please let's keep this respectful.",
                ),
                nlu,
            )
        if i in ("I064", "I140"):  # do not call: the tool saves its own outcome
            self._tool("mark_do_not_call")
            self.facts.outcome = "DO_NOT_CALL"
            self._tool("end_call")
            self.done, self.state, self.pending = True, "SX_END", None
            return self._turn(self._reply(i), nlu)
        if i in ("I062", "I079", "I142"):
            return self._transfer(TRANSFER_REASON.get(i, "customer_asked"), self._reply(i), nlu)
        if i in ("I141", "I068"):  # emergency / grief: stop, call back later
            return self._callback(self._reply(i), nlu, when="tomorrow")
        if i == "I066":  # OTP / card details: refuse, never repeat, carry on
            return self._turn(self._reply("I066") + " " + self._repeat_question(), nlu)
        if self.facts.angry_streak >= 2:  # R21
            self.pending = "transfer_offer"
            return self._turn(
                self._say(
                    "Aapki naraazgi sahi hai, iske liye maafi. Kya main aapko team se connect kar doon?",
                    "You're right to be upset, I'm sorry. Shall I connect you to our team?",
                ),
                nlu,
            )
        if (
            i == "I054"
            and nlu.emotion == "Hurried"
            and self.state != "S1_IDENTITY"
            and not re.search(r"\bcall\b", nlu.text.lower())
        ):
            self.pending = "yesno_date"  # hurried: one yes/no question instead of a callback (kit emotions)
            return self._turn(self._reply("I133"), nlu)
        if i in ("I054", "I083", "I075", "I118") and self.state != "S1_IDENTITY":
            if nlu.slots.time_pref or nlu.slots.day:
                return self._callback(self._reply(i), nlu, when=self._when(nlu))
            self.pending = "callback_time"
            return self._turn(self._reply("I054"), nlu)
        if i in ("I059", "I060"):
            self.lang = "English" if i == "I059" else "Hinglish"
            return self._turn(self._reply(i) + " " + self._repeat_question(), nlu)
        return None

    # ------------------------------------------------------------------ identity (step 1)
    def _identity(self, nlu: NLUResult) -> AgentTurn:
        i = nlu.intent
        if i in ("I003", "I076"):
            return self._save_and_close("WRONG_NUMBER", nlu, closing=self._reply(i))
        if i in ("I004", "I077"):
            self.pending = "callback_time"
            self.state = "S1_IDENTITY_OTHER"
            return self._turn(self._reply(i), nlu)
        if i in ("I005", "I074"):
            self.facts.identity_confirmed = True
            self.facts.receiver_name = "family member"
            self.state = "S4_SOLVE_DATE"
            return self._turn(self._reply(i), nlu)
        if i in ("I002", "I073", "I006", "I007", "I008", "I078"):
            return self._turn(self._reply(i), nlu)
        if i in ("I001", "I129") or nlu.yes or nlu.listening_only:
            return self._ask_reason(nlu)
        if i and self.kit.intents[i].category not in ("Identity",):
            # They answered with the task itself ("haan kal bhej do"): treat as confirmed and handle it.
            self.facts.identity_confirmed = True
            self.state = "S3_LISTEN"
            return self._route(nlu)
        if nlu.slots.day:
            self.facts.identity_confirmed = True
            self.state = "S3_LISTEN"
            return self._route(nlu)
        self.facts.unclear_streak += 1
        if self.facts.unclear_streak >= 2:
            return self._callback(
                self._say("Main baad mein call karti hoon.", "I'll call back later."), nlu, when="tomorrow"
            )
        return self._turn(
            self._say(
                f"Kya main {self.ctx.customer_name} ji se baat kar rahi hoon?",
                f"Am I speaking with {self.ctx.customer_name}?",
            ),
            nlu,
        )

    # ------------------------------------------------------------------ answers to our own question
    def _answer_pending(self, nlu: NLUResult) -> AgentTurn | None:
        p = self.pending
        f = self.facts
        if p == "callback_time":
            if nlu.intent in ("I005", "I074") or re.search(
                r"\b(le lunga|le lungi|main le|le lenge|receive)\b", nlu.text.lower()
            ):
                self.facts.receiver_name = "family member"
                self.facts.identity_confirmed = True
                return self._offer_date(nlu)
            if (
                nlu.intent
                and self.kit.intents[nlu.intent].outcome in ("REATTEMPT_CONFIRMED", "RESCHEDULED")
                and not nlu.slots.time_pref
            ):
                return self._offer_date(nlu)  # "haan bhej do": they want delivery, not a callback
            if nlu.no and not (nlu.slots.time_pref or nlu.slots.day):
                return self._callback(
                    self._say("Theek hai, main kal call karungi.", "Okay, I'll call tomorrow."), nlu, when="tomorrow"
                )
            return self._callback(
                self._say("Theek hai, main tab call karungi. Dhanyavaad.", "Okay, I'll call then. Thank you."),
                nlu,
                when=self._when(nlu),
            )
        if p == "transfer_offer":
            if nlu.yes:
                return self._transfer(
                    "complaint", self._say("Zaroor, main abhi connect karti hoon.", "Sure, connecting you now."), nlu
                )
            self.pending = None
            return self._turn(self._repeat_question(), nlu)
        if p == "confirm":
            if nlu.listening_only or (not nlu.yes and not nlu.no and not nlu.intent and not nlu.slots.day):
                # kit trap 7: "haan haan / hmm / achha" is listening, not consent: ask a direct yes/no
                return self._turn(
                    self._say("Bas ek baar confirm kar dijiye, haan ya na? ", "Just to confirm, yes or no? ")
                    + self._confirm_sentence(),
                    nlu,
                )
            if nlu.yes and not nlu.no:
                return self._save_and_close(f.outcome or "REATTEMPT_CONFIRMED", nlu)
            # correction: reprocess what they said
            self.state, self.pending = "S3_LISTEN", None
            if nlu.slots.day or nlu.intent:
                return self._route(nlu)
            return self._turn(
                self._say(
                    "Achha, kya badalna hai? Din, address ya number?",
                    "Okay, what should I change? The day, address or number?",
                ),
                nlu,
            )
        if p == "cancel_confirm":
            if (nlu.yes and not nlu.no and not nlu.listening_only) or nlu.intent == "I043":
                return self._save_and_close(f.outcome or "CANCEL_RTO", nlu)
            if nlu.intent == "I124" or nlu.no or nlu.slots.day:
                f.outcome = None
                return self._offer_date(nlu, changed_mind=True)
            return self._turn(
                self._say("Toh main order cancel kar doon? Haan ya na?", "So shall I cancel the order? Yes or no?"), nlu
            )
        if p == "cancel_reason":
            f.cancel_reason_asked = True
            if (
                nlu.intent in ("I009", "I010", "I124", "I080")
                and not re.search(r"\bcancel\b", nlu.text.lower())
                and re.search(
                    r"\b(bhej|bhejo|de do|de jao|deliver|send|rakh|le lunga|le lungi|chahiye)\b", nlu.text.lower()
                )
            ):
                return self._offer_date(nlu, changed_mind=True)  # they changed their mind: deliver
            if nlu.intent in ("I044", "I045", "I046", "I050", "I053", "I120", "I126", "I043"):
                return self._route(nlu)
            if nlu.intent in ("I035", "I017", "I015", "I049", "I048") or nlu.slots.day:
                return self._route(nlu)
            f.outcome = "CANCEL_RTO"
            self.pending, self.state = "cancel_confirm", "S5_CONFIRM"
            return self._turn(
                self._say(
                    "Samajh gayi. Toh main order cancel kar doon? Haan ya na?",
                    "I understand. So shall I cancel the order? Yes or no?",
                ),
                nlu,
            )
        if p and p.startswith("address:"):
            return self._collect_address(nlu)
        if p == "phone":
            if nlu.slots.phone:
                f.new_phone = nlu.slots.phone
                self.pending = "phone_confirm"
                return self._turn(
                    self._say(
                        f"Number hai {phone_in_pairs(f.new_phone)}. Sahi hai?",
                        f"The number is {phone_in_pairs(f.new_phone)}. Is that right?",
                    ),
                    nlu,
                )
            return self._turn(
                self._say("Ji, poora das digit ka number bataiye.", "Please tell me the full ten-digit number."), nlu
            )
        if p == "phone_confirm":
            if nlu.yes and not nlu.no:
                self._tool("update_delivery_details", phone=f.new_phone)
                f.outcome = "REATTEMPT_PHONE_UPDATED"
                return self._offer_date(nlu)
            self.pending = "phone"
            return self._turn(
                self._say("Maaf kijiye, number dobara bataiye.", "Sorry, please tell me the number again."), nlu
            )
        if p == "already_date":
            return self._save_and_close("ALREADY_DELIVERED", nlu)
        if p == "receiver":
            if nlu.no and not nlu.yes:
                f.receiver_name = "family member or neighbour"
            return self._confirm(nlu)
        if p in ("date", "reason", "yesno_date"):
            return None  # routed below
        return None

    # ------------------------------------------------------------------ routing by what the customer meant
    def _route(self, nlu: NLUResult) -> AgentTurn:
        i = nlu.intent
        f = self.facts
        intent = self.kit.intents.get(i) if i else None
        low = nlu.text.lower()
        if i in ("I007", "I008"):
            f.suspicious = True
        elif f.suspicious and re.search(
            r"\b(check|verify|confirm|dekh)\w*\b.*\b(karunga|karungi|lunga|lungi|loonga|"
            r"loongi|karke|first)\b|\bpehle\b.*\b(check|verify|dekh)",
            low,
        ):
            self.pending = "callback_time"  # a cautious customer wants to verify first: let them, call back
            return self._turn(
                self._say(
                    "Bilkul, check kar lijiye. Main shaam ko paanch baje call karoon?",
                    "Of course, please check. Shall I call you at 5 pm?",
                ),
                nlu,
            )
        if i == "I040" and self.ctx.payment_mode.lower().startswith("prepaid"):  # R16: record matches, not a dispute
            refund = self._s("refund_policy") or self._say(
                "Refund ki jaankari team aapko bhejegi.", "Our team will send you the refund details."
            )
            if re.search(r"don't need|dont need|nahi chahiye|not needed|cancel", low):
                f.cancel_reason_asked = True
                return self._handle_cancel(
                    nlu,
                    soft=False,
                    reply=refund
                    + " "
                    + self._say("Kya main order cancel kar doon?", "Would you like me to cancel the order?"),
                )
            return self._turn(
                self._say(
                    "Ji, aapka order prepaid hai, kuch pay nahi karna. ", "Yes, your order is prepaid; nothing to pay. "
                )
                + self._repeat_question(),
                nlu,
            )
        if i in FAKE_ATTEMPT_INTENTS or nlu.fake_attempt:  # R08
            f.fake_attempt = True
        if i in INTENT_REASON:
            f.actual_reason = INTENT_REASON[i]
        if nlu.slots.time_pref:
            f.time_pref = nlu.slots.time_pref

        if (
            (intent is None or intent.outcome is None)
            and self.pending in ("reason", "date", "yesno_date")
            and (nlu.yes or nlu.listening_only or nlu.slots.day)
            and not nlu.no
        ):
            return self._offer_date(nlu)
        s = nlu.slots
        if s.moved_city and (not self.ctx.city or s.moved_city != self.ctx.city.lower()):  # R12: other city
            return self._transfer("different_pincode", self._reply("I023"), nlu)
        if intent is None and (s.house_no or s.landmark or (s.pincode and s.pincode != self.ctx.pincode)):
            return self._collect_address(nlu)
        if intent is None and s.phone:
            self.facts.outcome = "REATTEMPT_PHONE_UPDATED"
            self.pending = "phone"
            return self._answer_pending(nlu) or self._unclear(nlu)
        if (
            intent is None
            and not nlu.yes
            and not s.day
            and re.search(
                r"\?|\b(kya|kaise|kab|kyun|kyu|milega|hoga|kitna|what|how|when|why|will|can i)\b", nlu.text.lower()
            )
        ):
            return self._transfer("unknown_question", self._reply("I072"), nlu)  # never guess
        if intent is None:
            if nlu.slots.day and not nlu.no:
                return self._offer_date(nlu)
            if self.pending in ("reason", "date", "yesno_date") and nlu.yes and not nlu.no:
                return self._offer_date(nlu)
            if self.pending in ("reason", "yesno_date") and nlu.no:
                return self._handle_cancel(nlu, soft=True)
            return self._unclear(nlu)

        assert i is not None
        out = intent.outcome
        if i == "I124" or (i in ("I080", "I009", "I010") and nlu.yes):
            return self._offer_date(nlu, changed_mind=(i == "I124"))
        if out == "SELF_PICKUP" and not re.search(
            r"\b(centre|center|hub|office|pickup|pick up|aake|aa ke|aakar|khud|"
            r"collect|godown|warehouse)\b",
            low,
        ):
            out = "REATTEMPT_CONFIRMED"  # "kal le lunga" = I'll receive it tomorrow, not self pickup
        if out == "REATTEMPT_PHONE_UPDATED" and nlu.slots.house_no and not nlu.slots.phone:
            return self._collect_address(nlu)  # "makaan number 45": an address number, not a phone number
        if out == "HUMAN_TRANSFER":
            if i == "I023" and nlu.slots.pincode and nlu.slots.pincode == self.ctx.pincode:
                return self._collect_address(nlu)
            return self._transfer(TRANSFER_REASON.get(i, "complaint"), self._reply(i), nlu)
        if out == "WRONG_NUMBER":
            return self._save_and_close("WRONG_NUMBER", nlu, closing=self._reply(i))
        if i in ("I004", "I077"):  # someone else answered mid-call: ask when, they may offer to receive
            self.pending = "callback_time"
            return self._turn(self._reply(i), nlu)
        if out == "CALLBACK":
            if i in ("I020",):  # unsure: offer a date first (kit next step), callback if still unsure
                self.pending = "yesno_date"
                return self._turn(self._reply(i), nlu)
            return self._callback(self._reply(i), nlu, when=self._when(nlu))
        if out == "ALREADY_DELIVERED":
            f.outcome = "ALREADY_DELIVERED"
            self.pending = "already_date"
            return self._turn(self._reply(i), nlu)
        if out == "ORDER_DENIED":
            f.outcome = "ORDER_DENIED"
            self.pending, self.state = "cancel_confirm", "S5_CONFIRM"
            return self._turn(
                self._reply(i)
                + " "
                + self._say("Toh main ise wapas bhej doon? Haan ya na?", "So shall I send it back? Yes or no?"),
                nlu,
            )
        if i in ("I042", "I117"):
            return self._handle_cancel(nlu, soft=True, reply=self._reply(i))
        if out == "CANCEL_RTO":
            return self._handle_cancel(nlu, soft=i not in ("I043", "I121"), reply=self._reply(i), intent_id=i)
        if out == "REATTEMPT_ADDRESS_UPDATED":
            if i in ("I025",):
                self._tool("send_whatsapp", message_type="location_request")
            f.outcome = "REATTEMPT_ADDRESS_UPDATED"
            return self._collect_address(nlu, reply=self._reply(i))
        if out == "REATTEMPT_PHONE_UPDATED":
            f.outcome = "REATTEMPT_PHONE_UPDATED"
            if nlu.slots.phone:
                self.pending = "phone"
                return self._answer_pending(nlu) or self._unclear(nlu)
            self.pending, self.state = "phone", "S4_SOLVE_PHONE"
            return self._turn(self._reply(i), nlu)
        if out == "PREPAID_LINK_SENT":
            if self.ctx.payment_mode.lower().startswith("prepaid"):  # R16
                return self._offer_date(nlu)
            self._tool("send_whatsapp", message_type="payment_link")
            f.outcome = "PREPAID_LINK_SENT"
            return self._offer_date(nlu, reply=self._reply(i))
        if out == "SELF_PICKUP":
            self._tool("send_whatsapp", message_type="hub_details")
            f.outcome = "SELF_PICKUP"
            return self._offer_date(nlu, reply=self._reply(i))
        if out in ("REATTEMPT_CONFIRMED", "RESCHEDULED"):
            if i in ("I015", "I017", "I018", "I088", "I089") and not nlu.slots.day:
                self.pending, self.state = "date", "S4_SOLVE_DATE"
                if i == "I018":
                    f.receiver_name = "guard or neighbour"
                return self._turn(self._reply(i), nlu)
            return self._offer_date(nlu, reply=None if nlu.slots.day else self._reply(i))
        # information / call-control intents without an outcome: answer, then repeat our question
        reply = self._reply(i)
        return self._turn((reply + " " + self._repeat_question()).strip(), nlu)

    def _unclear(self, nlu: NLUResult) -> AgentTurn:
        f = self.facts
        f.unclear_streak += 1
        if f.unclear_streak >= 3:  # S3: not understood 3 times -> callback
            return self._callback(
                self._say(
                    "Awaaz saaf nahi aa rahi. Main baad mein call karti hoon.",
                    "I can't hear you clearly. I'll call back later.",
                ),
                nlu,
                when="tomorrow",
            )
        if f.unclear_streak == 2:  # R20: switch to yes/no
            self.pending = "yesno_date"
            return self._turn(
                self._say(
                    f"Kya main {spoken_date(self.ctx.earliest_date, self.lang)} ko delivery laga doon? Haan ya na?",
                    f"Shall I arrange delivery on {spoken_date(self.ctx.earliest_date, self.lang)}? Yes or no?",
                ),
                nlu,
            )
        return self._turn(self._reply("I057"), nlu)

    def _repeat_question(self) -> str:
        p = self.pending
        if p == "confirm":
            return self._confirm_sentence()
        if p and p.startswith("address:"):
            return self._address_question(p.split(":")[1])
        if p == "phone":
            return self._say("Number bataiye.", "Please tell me the number.")
        if p == "cancel_confirm":
            return self._say("Order cancel kar doon? Haan ya na?", "Shall I cancel the order? Yes or no?")
        if p == "identity":
            return self._say(
                f"Kya meri baat {self.ctx.customer_name} ji se ho rahi hai?",
                f"Am I speaking with {self.ctx.customer_name}?",
            )
        return self._say(
            f"Kya main {spoken_date(self.ctx.earliest_date, self.lang)} ko delivery laga doon?",
            f"Shall I arrange delivery on {spoken_date(self.ctx.earliest_date, self.lang)}?",
        )

    # ------------------------------------------------------------------ solve: date (R07, R17, R18)
    def _offer_date(self, nlu: NLUResult, *, reply: str | None = None, changed_mind: bool = False) -> AgentTurn:
        f, c = self.facts, self.ctx
        assert c.earliest_date and c.latest_date
        self.state = "S4_SOLVE_DATE"
        if nlu.slots.date_vague == "next_week":
            f.next_week = True
        day = nlu.slots.day
        if (
            day
            and f.next_week
            and (day - c.today).days < 7
            and (nlu.slots.date_expression or "") not in ("kal", "parso", "tomorrow", "aaj", "today")
        ):
            day += timedelta(days=7)  # "agle hafte" ... "budhvar" = next week's Wednesday
        d = day or f.requested_date or c.earliest_date
        prefix = (reply + " ") if reply else ""
        if d < c.earliest_date:
            prefix += self._say(
                f"Sabse jaldi {spoken_date(c.earliest_date, self.lang)} ho sakta hai. ",
                f"The earliest possible is {spoken_date(c.earliest_date, self.lang)}. ",
            )
            d = c.earliest_date
        # R18 (Sunday -> Monday, or Saturday when Monday is too late) only when Saturday is still inside the courier's
        # window; a Sunday further away goes to R17, which offers the latest date (never a date past the window)
        sunday_ok = self._s("sunday_delivery", "No") == "Yes"
        if d.weekday() == 6 and not sunday_ok and d - timedelta(days=1) <= c.latest_date:
            monday = d + timedelta(days=1)
            if monday > c.latest_date:
                monday = d - timedelta(days=1)
            f.requested_date = monday
            self._set_delivery_outcome()
            self.pending, self.state = "confirm", "S5_CONFIRM"
            return self._turn(
                prefix
                + self._say(
                    f"Sunday ko delivery nahi hoti. Toh {spoken_date(monday, self.lang)} ko bhej doon?",
                    f"There's no delivery on Sunday. Shall I send it on {spoken_date(monday, self.lang)}?",
                ),
                nlu,
            )
        if reply and reply.rstrip().endswith("?") and not nlu.slots.day:
            # the kit's reply already asks a question: one question per turn
            f.requested_date = d
            self.pending, self.state = "date", "S4_SOLVE_DATE"
            return self._turn(reply, nlu)
        if d > c.latest_date:  # R17: offer latest_date (or another receiver)
            latest = c.latest_date
            if latest.weekday() == 6 and self._s("sunday_delivery", "No") != "Yes":
                latest -= timedelta(days=1)
            f.requested_date = latest
            self._set_delivery_outcome()
            self.pending, self.state = "confirm", "S5_CONFIRM"
            return self._turn(
                prefix
                + self._say(
                    f"Courier parcel sirf {spoken_date(latest, self.lang)} tak rok sakta hai. "
                    f"Kya {spoken_date(latest, self.lang)} "
                    "ko bhej doon, ya us din koi aur le lega?",
                    f"The courier can only hold it until {spoken_date(latest, self.lang)}. Shall I send it on "
                    f"{spoken_date(latest, self.lang)}, or can someone else receive it then?",
                ),
                nlu,
            )
        f.requested_date = d
        self._set_delivery_outcome()
        if changed_mind:
            prefix += self._say("Theek hai, toh cancel nahi. ", "Okay, so no cancellation. ")
        return self._confirm(nlu, prefix=prefix)

    def _set_delivery_outcome(self) -> None:
        f = self.facts
        if f.outcome in ("REATTEMPT_ADDRESS_UPDATED", "REATTEMPT_PHONE_UPDATED", "SELF_PICKUP", "PREPAID_LINK_SENT"):
            return
        f.outcome = (
            "RESCHEDULED" if f.requested_date and f.requested_date > self.ctx.earliest_date else "REATTEMPT_CONFIRMED"
        )

    # ------------------------------------------------------------------ solve: address (R12, R13)
    ADDRESS_FIELDS = ("house_no", "street_area", "landmark", "pincode")

    def _address_question(self, fld: str) -> str:
        q = {
            "house_no": ("Pehle house ya flat number bataiye.", "First, your house or flat number?"),
            "street_area": ("Gali ya area ka naam?", "And the street or area?"),
            "landmark": ("Paas ka koi landmark?", "Any landmark nearby?"),
            "pincode": ("Aur pincode?", "And the pincode?"),
        }[fld]
        return self._say(*q)

    def _collect_address(self, nlu: NLUResult, reply: str | None = None) -> AgentTurn:
        f = self.facts
        self.state = "S4_SOLVE_ADDRESS"
        f.outcome = f.outcome if f.outcome in ("REATTEMPT_ADDRESS_UPDATED",) else "REATTEMPT_ADDRESS_UPDATED"
        current = self.pending.split(":")[1] if self.pending and self.pending.startswith("address:") else None
        s = nlu.slots
        if s.house_no and "house_no" not in f.address:
            f.address["house_no"] = s.house_no
        if s.pincode:
            f.address["pincode"] = s.pincode
        if s.landmark and "landmark" not in f.address:
            f.address["landmark"] = s.landmark
        yesno_only = (
            (nlu.yes or nlu.no or nlu.listening_only) and not re.search(r"\d", nlu.text) and len(nlu.text.split()) <= 3
        )
        if current and current not in f.address and current != "house_no" and current != "pincode" and not yesno_only:
            text = nlu.text.strip()
            if text and not nlu.no:
                f.address[current] = text[:120]
        elif (
            current == "house_no" and "house_no" not in f.address and nlu.text.strip() and not nlu.no and not yesno_only
        ):
            f.address["house_no"] = nlu.text.strip()[:40]
        if f.address.get("pincode") and self.ctx.pincode and f.address["pincode"] != self.ctx.pincode:  # R12
            return self._transfer("different_pincode", self._reply("I023"), nlu)
        missing = [x for x in self.ADDRESS_FIELDS if x not in f.address]
        if self.ctx.pincode and "pincode" in missing and len(missing) == 1:
            f.address["pincode"] = self.ctx.pincode  # same pincode as the order: nothing to ask
            missing = []
        if missing:
            self.pending = f"address:{missing[0]}"
            question = self._address_question(missing[0])
            if reply and current is None and (reply.rstrip().endswith("?") or question.lower() in reply.lower()):
                low = reply.lower()
                for fld, cue in (
                    ("pincode", "pincode"),
                    ("landmark", "landmark"),
                    ("house_no", "house"),
                    ("house_no", "flat"),
                    ("street_area", "gali"),
                ):
                    if cue in low and fld in missing:
                        self.pending = f"address:{fld}"
                        break
                return self._turn(reply, nlu)
            prefix = (reply + " ") if reply and current is None else ""
            return self._turn(prefix + self._address_question(missing[0]), nlu)
        res = self._tool("check_pincode", pincode=f.address["pincode"])
        if res.ok and not res.data.get("serviceable", True):
            return self._transfer(
                "different_pincode",
                self._say(
                    "Yeh pincode courier ke area mein nahi hai. Main team se connect karti hoon.",
                    "This pincode isn't covered by the courier. I'll connect you to our team.",
                ),
                nlu,
            )
        self._tool("update_delivery_details", **f.address)
        return self._offer_date(nlu)

    # ------------------------------------------------------------------ cancel (R10, R11, R16, rule 5/6)
    def _handle_cancel(
        self, nlu: NLUResult, *, soft: bool, reply: str | None = None, intent_id: str | None = None
    ) -> AgentTurn:
        f = self.facts
        self.state = "S4_SOLVE_CANCEL"
        if soft and not f.cancel_reason_asked:
            f.cancel_reason_asked = True
            self.pending = "cancel_reason"
            return self._turn(reply or self._reply("I042"), nlu)
        f.outcome = "CANCEL_RTO"
        self.pending, self.state = "cancel_confirm", "S5_CONFIRM"
        prepaid = self.ctx.payment_mode.lower().startswith("prepaid")
        refund = (self._s("refund_policy") + " ") if prepaid and self._s("refund_policy") else ""
        if intent_id in ("I044", "I120") and f.offers_made < 2:  # R11: at most two offers
            f.offers_made += 1
        text = reply or self._say(
            "Theek hai. Toh main order cancel kar doon? Haan ya na?", "Okay. So shall I cancel the order? Yes or no?"
        )
        if "cancel" not in text.lower():
            text += " " + self._say("Order cancel kar doon? Haan ya na?", "Shall I cancel the order? Yes or no?")
        return self._turn((refund + text).strip(), nlu)

    # ------------------------------------------------------------------ confirm / save / close (steps 5-7)
    def _confirm_sentence(self) -> str:
        f, c = self.facts, self.ctx
        d = spoken_date(f.requested_date or c.earliest_date, self.lang)
        where = c.address_short
        if f.address:
            where = ", ".join(v for k, v in f.address.items() if k != "pincode")
        cod = not c.payment_mode.lower().startswith("prepaid") and f.outcome != "PREPAID_LINK_SENT"
        amount = c.amount_words or (
            f"{c.amount} {'rupees' if self.lang == 'English' else 'rupaye'}" if c.amount else ""
        )
        if f.outcome == "SELF_PICKUP":
            return self._say(
                f"Toh aap {d} ko centre se parcel le lenge. Sahi hai?",
                f"So you'll collect the parcel from the centre on {d}. Is that right?",
            )
        if f.last_attempt_request:
            return self._say(
                f"Main courier se {d} ki ek aur try ki request kar rahi hoon. Theek hai?",
                f"I'll request one more attempt from the courier for {d}. Is that okay?",
            )
        hi = f"Toh parcel {d} ko" + (f" {where} par" if where else "") + " aayega"
        en = f"So the parcel will come on {d}" + (f" to {where}" if where else "")
        if cod and amount:
            hi += f", aur {amount} ready rakhna hai"
            en += f", and please keep {amount} ready"
        if f.new_phone:
            hi += f", rider {phone_in_pairs(f.new_phone)} par call karega"
            en += f", and the rider will call {phone_in_pairs(f.new_phone)}"
        return self._say(hi + ". Sahi hai?", en + ". Is that right?")

    def _confirm(self, nlu: NLUResult | None, prefix: str = "") -> AgentTurn:
        self.state, self.pending = "S5_CONFIRM", "confirm"
        return self._turn((prefix + self._confirm_sentence()).strip(), nlu)

    def _summary(self, outcome: str) -> str:
        f = self.facts
        bits = [outcome.replace("_", " ").lower()]
        if f.requested_date and outcome in DELIVERY_OUTCOMES:
            bits.append(f"date {f.requested_date.isoformat()}")
        if f.time_pref:
            bits.append(f"slot {f.time_pref}")
        if f.fake_attempt:
            bits.append("customer says courier did not attempt")
        if f.address:
            bits.append("address updated")
        if f.new_phone:
            bits.append("new phone collected")
        if f.callback_time:
            bits.append(f"callback {f.callback_time}")
        return ("; ".join(bits))[:200]

    def _save_and_close(self, outcome: str, nlu: NLUResult | None, closing: str | None = None) -> AgentTurn:
        f = self.facts
        f.outcome = outcome
        self.state = "S6_SAVE"
        args = {
            "disposition": outcome,
            "actual_reason_code": f.actual_reason or self.ctx.ndr_reason_code or "N00",
            "fake_attempt": f.fake_attempt,
            "summary": self._summary(outcome),
            "emotion": f.emotion,
            "last_attempt_request": f.last_attempt_request,
            "reattempt_date": f.requested_date.isoformat()
            if f.requested_date and outcome in DELIVERY_OUTCOMES
            else None,
            "time_preference": f.time_pref,
            "receiver_name": f.receiver_name,
        }
        res = self._tool("save_ndr_outcome", **args)
        if not res.ok:
            res = self._tool("save_ndr_outcome", **args)  # R23: retry once
        if not res.ok:
            f.outcome = "HUMAN_TRANSFER"
            say = self._say(
                "Main request note kar rahi hoon, team confirm karegi.",
                "I'm noting your request; our team will confirm it.",
            )
            if self._in_human_hours():
                self._tool("transfer_to_human", reason="system_error", summary=self._summary(outcome))
            else:
                self._tool("schedule_callback", callback_time="tomorrow", note="save failed")
                f.outcome = "CALLBACK"
            return self._end(say, nlu)
        if closing is None:
            name = self.ctx.customer_name
            if outcome in ("CANCEL_RTO", "ORDER_DENIED"):
                closing = self._say(
                    f"Ho gaya, order cancel kar diya hai. Dhanyavaad {name} ji.",
                    f"Done, the order is cancelled. Thank you, {name}.",
                )
            elif outcome == "ALREADY_DELIVERED":
                closing = self._say(
                    f"Shukriya batane ke liye, {name} ji. Aapka din shubh ho.",
                    f"Thanks for letting us know, {name}. Have a good day.",
                )
            elif outcome in DELIVERY_OUTCOMES:
                closing = self._say(
                    f"Ho gaya, request save ho gayi. Dhanyavaad {name} ji. Rider aane se pehle call karega, "
                    "please phone utha lijiyega. Aapka din shubh ho.",
                    f"Done, it's saved. Thank you, {name}. The rider will call before coming, please "
                    "pick up. Have a good day.",
                )
            else:
                closing = self._say("Dhanyavaad.", "Thank you.")
        return self._end(closing, nlu)

    def _end(self, say: str, nlu: NLUResult | None) -> AgentTurn:
        self._tool("end_call")
        self.done, self.state, self.pending = True, "SX_END", None
        return self._turn(say, nlu)

    def _transfer(self, reason: str, say: str, nlu: NLUResult | None = None) -> AgentTurn:
        f = self.facts
        if not self._in_human_hours():  # rule 8: outside human hours -> callback
            return self._callback(
                say
                + " "
                + self._say(
                    "Team abhi available nahi hai, kal aapko call aayega.",
                    "The team isn't available right now; they'll call you tomorrow.",
                ),
                nlu,
                when="tomorrow",
            )
        f.transfer_reason = reason
        res = self._tool("transfer_to_human", reason=reason, summary=self._summary("HUMAN_TRANSFER"))
        f.outcome = "HUMAN_TRANSFER"
        self._tool(
            "save_ndr_outcome",
            disposition="HUMAN_TRANSFER",
            actual_reason_code=f.actual_reason or "N00",
            fake_attempt=f.fake_attempt,
            summary=self._summary("HUMAN_TRANSFER"),
            emotion=f.emotion,
        )
        self.done, self.state, self.pending = True, "SX_TRANSFER", None
        if not res.ok:
            say = self._say(
                "Team abhi connect nahi ho pa rahi, woh aapko call karenge.",
                "I couldn't connect the team right now; they will call you.",
            )
        return self._turn(say, nlu)

    def _when(self, nlu: NLUResult) -> str:
        s = nlu.slots
        if s.day and s.time_pref:
            return f"{s.day.isoformat()} {s.time_pref}"
        if s.day:
            return s.day.isoformat()
        return s.time_pref or "tomorrow"

    def _callback(self, say: str, nlu: NLUResult | None, *, when: str) -> AgentTurn:
        f = self.facts
        f.callback_time = when
        self._tool("schedule_callback", callback_time=when, note=self._summary("CALLBACK"))
        return self._save_and_close("CALLBACK", nlu, closing=say)

    def end_for_time(self) -> AgentTurn:
        """The call reached its time limit (voice session guard): close politely and schedule a callback."""
        if self.done:
            return self._turn("", None)
        return self._callback(
            self._say(
                "Main aapka zyada time nahi lungi. Team aapko jaldi call karegi. Dhanyavaad.",
                "I won't take more of your time. Our team will call you back soon. Thank you.",
            ),
            None,
            when="tomorrow",
        )
