"""The 9 agent tools from the kit (3-advanced-functions.json) and executors that run them.

- InMemoryToolExecutor: records calls, never touches real systems. Used by the simulator, tests and evaluation.
- The platform executor (app.agent.platform_tools) maps the same calls onto real services.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

TOOL_NAMES = (
    "save_ndr_outcome",
    "update_delivery_details",
    "send_whatsapp",
    "schedule_callback",
    "transfer_to_human",
    "mark_do_not_call",
    "end_call",
    "get_call_context",
    "check_pincode",
)


@dataclass
class ToolResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    result: ToolResult

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "args": self.args,
            "ok": self.result.ok,
            "data": self.result.data,
            "error": self.result.error,
        }


class ToolExecutor(Protocol):
    def call(self, name: str, args: dict[str, Any]) -> ToolResult: ...


class InMemoryToolExecutor:
    """Sandbox: every call succeeds (unless told to fail) and is recorded. Nothing leaves the process."""

    def __init__(self, fail: dict[str, int] | None = None, serviceable_pincodes: set[str] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail = dict(fail or {})  # tool name -> how many times to fail before succeeding
        self.serviceable = serviceable_pincodes

    def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        if name not in TOOL_NAMES:
            return ToolResult(False, error=f"unknown tool {name}")
        self.calls.append((name, dict(args)))
        if self.fail.get(name, 0) > 0:
            self.fail[name] -= 1
            return ToolResult(False, error="simulated failure")
        if name == "check_pincode":
            ok = self.serviceable is None or str(args.get("pincode")) in self.serviceable
            return ToolResult(True, {"serviceable": ok})
        if name == "send_whatsapp":
            return ToolResult(True, {"sent": False, "note": "mock: WhatsApp sending needs owner approval"})
        return ToolResult(True, {"recorded": True})
