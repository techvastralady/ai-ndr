"""Adapter interface every order system / courier integration implements."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import datetime
from typing import Any, ClassVar

from app.integrations.schemas import ActionRequest, ActionResult, NormalizedNdr
from app.models.enums import ActionStatus, ActionType


class LiveModeBlocked(RuntimeError):
    """Raised when code would contact a real external system while live integrations are not approved."""


class IntegrationAdapter(ABC):
    provider: ClassVar[str]
    capabilities: ClassVar[frozenset[ActionType]] = frozenset()

    def __init__(self, *, settings: Mapping[str, Any], credentials: Mapping[str, Any], live: bool) -> None:
        self.settings = dict(settings)
        self.credentials = dict(credentials)
        self.live = live  # True only when integration mode=live AND the platform allows live integrations

    # --- inbound ---------------------------------------------------------------
    def verify_webhook(self, headers: Mapping[str, str], body: bytes, inbound_secret: str | None) -> bool:
        """Default: our own HMAC scheme (app.core.webhooks)."""
        from app.core.webhooks import SIGNATURE_HEADER, verify

        if not inbound_secret:
            return False
        header = headers.get(SIGNATURE_HEADER) or headers.get(SIGNATURE_HEADER.lower())
        return verify(inbound_secret, body, header)

    @abstractmethod
    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        """Convert an inbound webhook payload into normalized NDR events (may be empty)."""

    # --- outbound --------------------------------------------------------------
    async def fetch_ndr_events(self, since: datetime | None = None) -> list[NormalizedNdr]:
        """Pull NDRs from the source. Mock adapters generate synthetic ones."""
        return []

    async def submit_action(self, request: ActionRequest) -> ActionResult:
        if request.action_type not in self.capabilities:
            return ActionResult(
                status=ActionStatus.UNSUPPORTED,
                message=f"{self.provider} cannot perform '{request.action_type.value}'",
            )
        if not self.live:
            from app.integrations.mock_actions import simulate_action

            return simulate_action(request, provider=self.provider)
        return await self._submit_live(request)

    async def _submit_live(self, request: ActionRequest) -> ActionResult:
        raise LiveModeBlocked(f"Live actions for {self.provider} are not implemented/approved yet")
