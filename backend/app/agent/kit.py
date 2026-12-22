"""Loads the owner's agent kit (ai_lab/agent_kit) - the source of truth for how the agent talks and decides.

The kit's SQL file is executed into a private in-memory SQLite database and read into plain dataclasses. Editing
the kit files changes the agent; nothing here hard-codes the kit's lines.
"""

import json
import os
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

# The owner's kit is the source of truth. In Docker it is mounted read-only and found through AGENT_KIT_DIR.
DEFAULT_KIT_DIR = Path(os.environ.get("AGENT_KIT_DIR") or Path(__file__).resolve().parents[3] / "ai_lab" / "agent_kit")
SQL_FILE = "4-full-database.sql"
FUNCTIONS_FILE = "3-advanced-functions.json"
CONVERSATIONS_FILE = "6-training-conversations.jsonl"

# Outcome priority when several fit (system prompt section 12), most important first.
OUTCOME_PRIORITY = [
    "HUMAN_TRANSFER",
    "CANCEL_RTO",
    "PREPAID_LINK_SENT",
    "SELF_PICKUP",
    "REATTEMPT_ADDRESS_UPDATED",
    "REATTEMPT_PHONE_UPDATED",
    "RESCHEDULED",
    "REATTEMPT_CONFIRMED",
]


@dataclass(frozen=True)
class Reason:
    code: str
    reason: str
    question_hinglish: str
    question_english: str
    steps: str


@dataclass(frozen=True)
class Intent:
    id: str
    category: str
    level: str
    reply_hinglish: str
    reply_english: str
    next_step: str
    function: str | None
    outcome: str | None
    phrases: tuple[str, ...]


@dataclass(frozen=True)
class TestCase:
    id: int
    level: str
    name: str
    reason_code: str
    customer_says: str
    agent_should: str
    expected_outcome: str


@dataclass(frozen=True)
class Conversation:
    id: int
    title: str
    reason_code: str
    language: str
    outcome: str
    turns: tuple[tuple[str, str], ...]  # (speaker, line)


@dataclass
class Kit:
    path: Path
    reasons: dict[str, Reason]
    intents: dict[str, Intent]
    outcomes: dict[str, dict[str, str]]
    rules: dict[str, dict[str, Any]]
    transitions: list[tuple[str, str, str]]
    states: list[str]
    traps: list[dict[str, str]]
    date_words: list[dict[str, str]]
    number_words: dict[str, str]
    negotiation: dict[str, dict[str, str]]
    settings: dict[str, str]
    placeholders: dict[str, str]
    remark_map: dict[str, str]
    test_cases: list[TestCase]
    conversations: list[Conversation]
    functions: list[dict[str, Any]]
    whatsapp_templates: dict[str, dict[str, str]]
    faqs: list[dict[str, str]] = field(default_factory=list)

    def remark_to_reason(self, remark: str | None) -> str | None:
        """Courier remark text -> N-code using the kit's courier_remark_map (exact, then contained phrase)."""
        if not remark:
            return None
        r = remark.strip().lower()
        if r in self.remark_map:
            return self.remark_map[r]
        best = max((k for k in self.remark_map if k in r), key=len, default=None)
        return self.remark_map[best] if best else None


def _rows(con: sqlite3.Connection, sql: str) -> list[sqlite3.Row]:
    return list(con.execute(sql))


def load_kit(path: Path | None = None) -> Kit:
    path = (path or DEFAULT_KIT_DIR).resolve()
    sql = (path / SQL_FILE).read_text(encoding="utf-8")
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(sql)

    phrases: dict[str, list[str]] = {}
    for r in _rows(con, "SELECT intent_id, phrase FROM intent_phrases ORDER BY phrase_id"):
        phrases.setdefault(r["intent_id"], []).append(r["phrase"])
    intents = {
        r["intent_id"]: Intent(
            id=r["intent_id"],
            category=r["category"],
            level=r["level"],
            reply_hinglish=r["reply_hinglish"] or "",
            reply_english=r["reply_english"] or "",
            next_step=r["next_step"] or "",
            function=r["function_name"],
            outcome=r["outcome"],
            phrases=tuple(phrases.get(r["intent_id"], [])),
        )
        for r in _rows(con, "SELECT * FROM intents")
    }
    turns: dict[int, list[tuple[str, str]]] = {}
    for r in _rows(
        con, "SELECT conversation_id, speaker, line FROM conversation_turns ORDER BY conversation_id, turn_no"
    ):
        turns.setdefault(r["conversation_id"], []).append((r["speaker"], r["line"]))
    functions = json.loads((path / FUNCTIONS_FILE).read_text(encoding="utf-8"))
    if isinstance(functions, dict):
        functions = functions.get("functions") or functions.get("tools") or []
    kit = Kit(
        path=path,
        reasons={
            r["reason_code"]: Reason(
                r["reason_code"],
                r["reason"],
                r["question_hinglish"] or "",
                r["question_english"] or "",
                r["steps"] or "",
            )
            for r in _rows(con, "SELECT * FROM ndr_reasons")
        },
        intents=intents,
        outcomes={r["outcome"]: dict(r) for r in _rows(con, "SELECT * FROM outcomes")},
        rules={r["rule_id"]: dict(r) for r in _rows(con, "SELECT * FROM decision_rules")},
        transitions=[
            (r["from_state"], r["event"], r["to_state"]) for r in _rows(con, "SELECT * FROM state_transitions")
        ],
        states=[r["state"] for r in _rows(con, "SELECT state FROM call_states")],
        traps=[dict(r) for r in _rows(con, "SELECT * FROM language_traps")],
        date_words=[dict(r) for r in _rows(con, "SELECT * FROM date_words")],
        number_words={r["spoken"].lower(): r["written_value"] for r in _rows(con, "SELECT * FROM number_words")},
        negotiation={r["situation"]: dict(r) for r in _rows(con, "SELECT * FROM negotiation")},
        settings={r["setting_key"]: r["setting_value"] for r in _rows(con, "SELECT * FROM settings")},
        placeholders={r["placeholder"]: r["how_to_fill"] for r in _rows(con, "SELECT * FROM placeholders")},
        remark_map={
            r["remark"].strip().lower(): r["reason_code"] for r in _rows(con, "SELECT * FROM courier_remark_map")
        },
        test_cases=[
            TestCase(
                r["test_id"],
                r["level"],
                r["test_name"],
                r["reason_code"],
                r["customer_says"],
                r["agent_should"],
                r["expected_outcome"],
            )
            for r in _rows(con, "SELECT * FROM test_cases")
        ],
        conversations=[
            Conversation(
                r["conversation_id"],
                r["title"],
                r["reason_code"],
                r["language"],
                r["outcome"],
                tuple(turns.get(r["conversation_id"], [])),
            )
            for r in _rows(con, "SELECT * FROM conversations")
        ],
        functions=functions,
        whatsapp_templates={r["template_key"]: dict(r) for r in _rows(con, "SELECT * FROM whatsapp_templates")},
        faqs=[dict(r) for r in _rows(con, "SELECT * FROM faqs")],
    )
    con.close()
    return kit


@lru_cache(maxsize=4)
def _cached(path: str, mtime: float) -> Kit:
    return load_kit(Path(path))


def get_kit(path: Path | None = None) -> Kit:
    """Cached kit; reloads automatically when the SQL file changes."""
    p = (path or DEFAULT_KIT_DIR).resolve()
    return _cached(str(p), (p / SQL_FILE).stat().st_mtime)
