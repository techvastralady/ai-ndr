"""Evaluate the dialog engine against the owner's kit: 55 test cases and 20 example conversations.

Honest scope: this measures the TEXT engine (no speech recognition errors) on the kit's own examples. Passing here is
necessary, not sufficient: real calls need speech recognition and real customer phrasing.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.agent.engine import AgentTurn, CallContext, DialogEngine
from app.agent.kit import Kit
from app.agent.nlu import NLU
from app.agent.platform_tools import ValidatingToolExecutor

TODAY = date(2026, 12, 22)  # a Tuesday, matching the kit's sample data
NOON = datetime(2026, 12, 22, 12, 0)
MAX_FOLLOW_UPS = 8


def sample_context(reason: str, *, prepaid: bool = False, attempts: int = 1, broken: int = 0) -> CallContext:
    return CallContext(
        awb="SAMPLE0001",
        customer_name="Rahul",
        ndr_reason_code=reason,
        product_name="Cotton Kurta",
        payment_mode="Prepaid" if prepaid else "COD",
        amount=799,
        amount_words="saat sau ninyanve rupaye",
        address_short="Shanti Nagar",
        pincode="302017",
        courier_name="Mock Express",
        attempt_count=attempts,
        earliest_date=TODAY + timedelta(days=1),
        latest_date=TODAY + timedelta(days=4),
        broken_promises=broken,
        today=TODAY,
    )


def cooperative_answer(turn: AgentTurn) -> str:
    """A simple, cooperative customer for follow-up questions after the test's own line."""
    p = turn.pending or ""
    say = turn.say.lower()
    if p == "confirm" or p == "cancel_confirm" or p == "phone_confirm" or "haan ya na" in say or "yes or no" in say:
        return "haan ji sahi hai"
    if p == "address:house_no":
        return "34"
    if p == "address:street_area":
        return "gali number 5"
    if p == "address:landmark":
        return "Shiv mandir ke paas"
    if p == "address:pincode":
        return "302017"
    if p == "phone":
        return "5555500123"
    if p == "callback_time":
        return "shaam ko"
    if p == "already_date":
        return "kal mila tha"
    if p == "cancel_reason":
        return "bas nahi chahiye"
    if re.search(r"house|flat|makaan|ghar ka number", say):
        return "34"
    if re.search(r"pincode", say):
        return "302017"
    if re.search(r"kaunsa din|which day|kis din|kab tak|when will", say):
        return "parso bhejna"
    if re.search(r"number bataiye|which number|better one|doosra number", say):
        return "5555500123"
    if p in ("date", "reason", "yesno_date") or "?" in say:
        return "haan kal bhej do"
    return "haan"


@dataclass
class CaseResult:
    id: int | str
    name: str
    expected: str
    got: str | None
    passed: bool
    transcript: list[dict[str, str]] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)  # invalid tool arguments (not simulated failures)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "expected": self.expected,
            "got": self.got,
            "passed": self.passed,
            "tool_errors": self.tool_errors,
            "transcript": self.transcript,
        }


def _context_for_test(name: str, says: str, reason: str) -> tuple[CallContext, bool]:
    n = f"{name} {says}".lower()
    prepaid = "prepaid" in n
    attempts = 3 if re.search(r"last attempt|attempts used|third attempt|3rd attempt", n) else 1
    broken = 2 if re.search(r"broken promise|second broken", n) else 0
    identity_done = not re.search(r"identity|wrong number|galat number|wife|husband|bhai|beta|child|someone else", n)
    return sample_context(reason or "N00", prepaid=prepaid, attempts=attempts, broken=broken), identity_done


def _tool_errors(eng: DialogEngine) -> list[str]:
    return [
        f"{c.name}: {c.result.error}" for c in eng.all_calls if c.result.error and c.result.error != "simulated failure"
    ]


def run_test_case(kit: Kit, nlu: NLU, tc: Any) -> CaseResult:
    ctx, identity_done = _context_for_test(tc.name, tc.customer_says, tc.reason_code)
    says = tc.customer_says
    fail = (
        {"save_ndr_outcome": 2} if re.search(r"function returns an error|save fails", f"{says} {tc.name}", re.I) else {}
    )
    eng = DialogEngine(
        kit,
        ctx,
        ValidatingToolExecutor(TODAY, fail=fail),
        settings={"brand_name": "Demo Store"},
        now=NOON,
        identity_confirmed=identity_done,
        nlu=nlu,
    )
    # stage directions in the kit, e.g. "(no speech)", "(to someone else) ...": silence or strip them
    spoken = (
        ""
        if re.fullmatch(r"\s*\((no speech|silence)[^)]*\)\s*", says, re.I)
        else re.sub(r"\([^)]*\)", " ", says).strip()
    )
    turn = eng.start()
    if not eng.done:
        turn = eng.turn(spoken)
    follow = 0
    while not eng.done and follow < MAX_FOLLOW_UPS:
        turn = eng.turn("" if spoken == "" else cooperative_answer(turn))  # silence tests stay silent
        follow += 1
    got = eng.facts.outcome
    return CaseResult(
        tc.id, tc.name, tc.expected_outcome, got, got == tc.expected_outcome, eng.transcript, _tool_errors(eng)
    )


def run_conversation(kit: Kit, nlu: NLU, conv: Any) -> CaseResult:
    ctx = sample_context(conv.reason_code or "N00", prepaid="prepaid" in conv.title.lower())
    ctx.language = "English" if (conv.language or "").lower().startswith("english") else "Hinglish"
    fail = {"save_ndr_outcome": 2} if re.search(r"save .*fail|function fails", conv.title, re.I) else {}
    eng = DialogEngine(
        kit,
        ctx,
        ValidatingToolExecutor(TODAY, fail=fail),
        settings={"brand_name": "Demo Store"},
        now=NOON,
        identity_confirmed=True,
        nlu=nlu,
    )
    turn = eng.start()
    for speaker, line in conv.turns:
        if speaker != "customer" or eng.done or line.startswith("[call connected"):
            continue
        turn = eng.turn("" if line.startswith("[silence") else line)
    follow = 0
    while not eng.done and follow < 3:  # let the engine finish its confirm/save after the scripted lines run out
        turn = eng.turn(cooperative_answer(turn))
        follow += 1
    got = eng.facts.outcome
    return CaseResult(conv.id, conv.title, conv.outcome, got, got == conv.outcome, eng.transcript, _tool_errors(eng))


_SYNTH = Path(__file__).resolve().parents[3] / "datasets" / "synthetic"
HOLDOUT_PATH = _SYNTH / "agent_holdout.jsonl"
HOLDOUT_V2_PATH = _SYNTH / "agent_holdout_v2.jsonl"


def load_holdout(path: Path = HOLDOUT_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def whisper_style(text: str) -> str:
    """How speech recognition writes the same words: capitalised, a comma after a leading yes/no, a full stop."""
    t = text.strip()
    if not t:
        return t
    t = re.sub(r"^(haan ji|haan|han|ji|yes|no|nahi|ok|okay)\b\s+", lambda m: m.group(1) + ", ", t, flags=re.I)
    t = t[0].upper() + t[1:]
    return t if t[-1] in ".?!" else t + "."


def run_holdout_case(kit: Kit, nlu: NLU, case: dict[str, Any], *, punctuate: bool = False) -> CaseResult:
    """Held-out scenarios written separately from the kit: the call starts at the identity question."""
    ctx = sample_context(case["reason"], prepaid=bool(case.get("prepaid")))
    eng = DialogEngine(
        kit, ctx, ValidatingToolExecutor(TODAY), settings={"brand_name": "Demo Store"}, now=NOON, nlu=nlu
    )
    turn = eng.start()
    for line in case["turns"]:
        if eng.done:
            break
        turn = eng.turn(whisper_style(line) if punctuate else line)
    silent = all(not t.strip() for t in case["turns"])
    follow = 0
    while not eng.done and follow < 3:
        turn = eng.turn("" if silent else cooperative_answer(turn))
        follow += 1
    got = eng.facts.outcome
    return CaseResult(
        case["id"],
        " / ".join(case["turns"])[:80],
        case["expected"],
        got,
        got == case["expected"],
        eng.transcript,
        _tool_errors(eng),
    )


# Scenarios that need the phone line itself (reconnect after a drop); covered in Phase 7, not in text.
NOT_TEXT_TESTABLE = re.compile(r"call drop|calls back", re.I)


def evaluate(kit: Kit) -> dict[str, Any]:
    nlu = NLU(kit)
    skipped = [
        {"id": tc.id, "name": tc.name, "why": "needs a real phone reconnect (Phase 7)"}
        for tc in kit.test_cases
        if NOT_TEXT_TESTABLE.search(f"{tc.name} {tc.customer_says}")
    ]
    tests = [
        run_test_case(kit, nlu, tc)
        for tc in kit.test_cases
        if not NOT_TEXT_TESTABLE.search(f"{tc.name} {tc.customer_says}")
    ]
    convs = [run_conversation(kit, nlu, c) for c in kit.conversations]
    holdout = [run_holdout_case(kit, nlu, c) for c in load_holdout()]
    holdout_v2 = [run_holdout_case(kit, nlu, c) for c in load_holdout(HOLDOUT_V2_PATH)]
    punctuated = [run_holdout_case(kit, nlu, c, punctuate=True) for c in load_holdout() + load_holdout(HOLDOUT_V2_PATH)]

    def summary(rs: list[CaseResult]) -> dict[str, Any]:
        by: dict[str, list[bool]] = {}
        for r in rs:
            by.setdefault(r.expected, []).append(r.passed)
        return {
            "total": len(rs),
            "passed": sum(r.passed for r in rs),
            "rate": round(sum(r.passed for r in rs) / len(rs), 4) if rs else None,
            "by_expected_outcome": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by.items())},
            "tool_errors": sum(len(r.tool_errors) for r in rs),
            "confusions": Counter(f"{r.expected} -> {r.got}" for r in rs if not r.passed).most_common(10),
        }

    return {
        "engine": "rules (kit-driven), no LLM",
        "today": TODAY.isoformat(),
        "test_cases": summary(tests),
        "conversations": summary(convs),
        "holdout": summary(holdout),
        "holdout_v2": summary(holdout_v2),
        "holdout_punctuated": summary(punctuated),
        "failed": [r.as_dict() for r in tests + convs + holdout + holdout_v2 + punctuated if not r.passed],
        "skipped": skipped,
        "note": "Text-only evaluation on the kit's own examples with a scripted cooperative follow-up customer. "
        "Does not include speech recognition errors.",
    }


# First, untuned runs of the held-out sets (recorded 2026-12-22, before any fix they prompted). These are the honest
# estimate of quality on unseen wording; the live numbers above go up as the sets become regression tests.
BLIND_FIRST_RUNS = {
    "holdout": {"passed": 31, "total": 40, "date": "2026-12-22"},
    "holdout_v2": {"passed": 22, "total": 30, "date": "2026-12-22"},
}


def main() -> None:
    import argparse

    from app.agent.kit import get_kit

    ap = argparse.ArgumentParser(description="Evaluate the NDR conversation agent on the owner's kit + held-out sets")
    ap.add_argument("--out", type=Path, help="write the full JSON report here")
    a = ap.parse_args()
    report = evaluate(get_kit())
    report["blind_first_runs"] = BLIND_FIRST_RUNS
    for part in ("test_cases", "conversations", "holdout", "holdout_v2"):
        s = report[part]
        print(f"{part:14} {s['passed']}/{s['total']}  invalid tool args: {s['tool_errors']}")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"report: {a.out}")


if __name__ == "__main__":
    main()
