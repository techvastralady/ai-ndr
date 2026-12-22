"""Mock order source: generates synthetic NDRs and simulates every action. Used before any real credentials."""

from datetime import datetime
from typing import Any, ClassVar

from app.integrations.base import IntegrationAdapter
from app.integrations.schemas import NormalizedNdr
from app.integrations.synthetic import generate_ndrs
from app.models.enums import ActionType


class MockAdapter(IntegrationAdapter):
    provider: ClassVar[str] = "mock"
    capabilities: ClassVar[frozenset[ActionType]] = frozenset(ActionType)

    async def fetch_ndr_events(self, since: datetime | None = None) -> list[NormalizedNdr]:
        count = int(self.settings.get("batch_size", 10))
        start = int(self.settings.get("next_index", 0))
        self.settings["next_index"] = start + count  # caller persists settings
        return generate_ndrs(count, seed=start, start_index=start)

    def parse_webhook(self, payload: Any) -> list[NormalizedNdr]:
        items = payload.get("ndr_events", []) if isinstance(payload, dict) else []
        return [NormalizedNdr.model_validate(i) for i in items]
