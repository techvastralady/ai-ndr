"""Provider-independent telephony interface. Phase 3: whole-call simulation; Phase 7 adds live audio streaming."""

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from app.agent.tools import ToolCall
from app.models.enums import CallStatus, Intent


@dataclass
class CallRequest:
    brand_id: uuid.UUID
    ndr_event_id: uuid.UUID
    to_phone: str  # E.164
    language: str
    attempt_number: int
    context: dict[str, Any] = field(default_factory=dict)  # order number, brand name, reason...


@dataclass
class CallResult:
    status: CallStatus
    provider_call_id: str | None = None
    intent: Intent | None = None
    confidence: float | None = None
    preferred_date: date | None = None
    duration_seconds: int = 0
    transcript: list[dict[str, Any]] = field(default_factory=list)
    opted_out: bool = False
    # Set by voice providers that ran the conversation agent: its tool calls are applied by apply_call_result.
    agent_calls: list[ToolCall] | None = None
    outcome: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)


class LiveCallsBlocked(RuntimeError):
    """A real call was about to be placed without owner approval / outside the safety rules."""


class TelephonyProvider(Protocol):
    name: str

    async def place_call(self, request: CallRequest) -> CallResult: ...
