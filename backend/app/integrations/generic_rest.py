"""Generic REST integration for any OMS/courier that can send/receive our documented JSON format.

Inbound webhook body: {"ndr_events": [<NormalizedNdr JSON>, ...]} signed with X-NDR-Signature.
Outbound actions (live mode only): POST {base_url}{actions_path} with the ActionRequest JSON; the remote must reply
{"status": "confirmed"|"rejected"|"pending", "message": "...", "reference": "..."}.
"""

from typing import Any, ClassVar

import httpx

from app.integrations.base import IntegrationAdapter
from app.integrations.schemas import ActionRequest, ActionResult, NormalizedNdr
from app.models.enums import ActionStatus, ActionType

_STATUS = {
    "confirmed": ActionStatus.CONFIRMED,
    "rejected": ActionStatus.REJECTED,
    "pending": ActionStatus.SUBMITTED,
}


class GenericRestAdapter(IntegrationAdapter):
    provider: ClassVar[str] = "generic_rest"
    capabilities: ClassVar[frozenset[ActionType]] = frozenset(ActionType)
    transport: httpx.AsyncBaseTransport | None = None  # tests inject httpx.MockTransport

    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        items = payload.get("ndr_events", []) if isinstance(payload, dict) else []
        return [NormalizedNdr.model_validate(i) for i in items]

    async def _submit_live(self, request: ActionRequest) -> ActionResult:
        base = str(self.settings.get("base_url", "")).rstrip("/")
        if not base.startswith("https://"):
            return ActionResult(status=ActionStatus.FAILED, message="base_url must be https://")
        headers = {}
        if token := self.credentials.get("api_token"):
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(transport=self.transport, timeout=10) as client:
            try:
                r = await client.post(
                    base + str(self.settings.get("actions_path", "/ndr/actions")),
                    json=request.model_dump(mode="json"),
                    headers=headers,
                )
            except httpx.HTTPError as exc:
                return ActionResult(status=ActionStatus.FAILED, message=f"Request failed: {type(exc).__name__}")
        if r.status_code >= 400:
            return ActionResult(status=ActionStatus.FAILED, message=f"Remote returned HTTP {r.status_code}")
        data = r.json()
        return ActionResult(
            status=_STATUS.get(str(data.get("status")), ActionStatus.FAILED),
            message=str(data.get("message", ""))[:500],
            external_ref=data.get("reference"),
        )
