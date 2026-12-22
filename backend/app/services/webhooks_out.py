"""Outbound webhooks to brand systems: signed, logged, retried with backoff.

Safety: in mock integrations mode only localhost URLs are actually contacted; others are held (not sent).
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import decrypt_str
from app.core.webhooks import SIGNATURE_HEADER, sign
from app.models import WebhookDelivery, WebhookEndpoint
from app.tenancy.repository import TenantRepository

EVENTS = ("ndr.created", "ndr.action_updated", "call.completed", "ndr.status_changed")
BACKOFF_MINUTES = [1, 5, 30, 120, 360]
MAX_ATTEMPTS = len(BACKOFF_MINUTES) + 1


async def enqueue(session: AsyncSession, brand_id: uuid.UUID, event: str, data: dict[str, Any]) -> int:
    endpoints = await TenantRepository(session, WebhookEndpoint, brand_id).list(WebhookEndpoint.enabled.is_(True))
    now = datetime.now(UTC)
    n = 0
    for ep in endpoints:
        if ep.events and event not in ep.events:
            continue
        session.add(
            WebhookDelivery(
                brand_id=brand_id,
                endpoint_id=ep.id,
                event=event,
                created_at=now,
                next_attempt_at=now,
                payload={"event": event, "created_at": now.isoformat(), "data": data},
            )
        )
        n += 1
    return n


def _allowed(settings: Settings, url: str) -> bool:
    if settings.integrations_mode == "live":
        return url.startswith("https://")
    return urlparse(url).hostname in ("localhost", "127.0.0.1")


async def deliver_due(
    session: AsyncSession,
    settings: Settings,
    brand_id: uuid.UUID,
    *,
    now: datetime | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    limit: int = 50,
) -> int:
    """Attempt due deliveries for one brand (session must already be scoped to it). Returns attempts made."""
    now = now or datetime.now(UTC)
    q = (
        select(WebhookDelivery)
        .where(
            WebhookDelivery.brand_id == brand_id,
            WebhookDelivery.status == "pending",
            WebhookDelivery.next_attempt_at <= now,
        )
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(limit)
    )
    deliveries = (await session.execute(q)).scalars().all()
    if not deliveries:
        return 0
    async with httpx.AsyncClient(transport=transport, timeout=10) as client:
        for d in deliveries:
            ep = await session.get(WebhookEndpoint, d.endpoint_id)
            if ep is None or not ep.enabled:
                d.status, d.last_error = "failed", "endpoint disabled or deleted"
                continue
            if not _allowed(settings, ep.url):
                d.status, d.last_error = "held", "Outbound delivery disabled in mock mode (non-localhost URL)"
                continue
            body = json.dumps(d.payload, separators=(",", ":")).encode()
            d.attempts += 1
            try:
                r = await client.post(
                    ep.url,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-NDR-Event": d.event,
                        "X-NDR-Delivery": str(d.id),
                        SIGNATURE_HEADER: sign(decrypt_str(settings, ep.secret_encrypted), body),
                    },
                )
                d.last_status_code = r.status_code
                ok = 200 <= r.status_code < 300
                d.last_error = None if ok else f"HTTP {r.status_code}"
            except httpx.HTTPError as exc:
                ok, d.last_error = False, type(exc).__name__
            if ok:
                d.status = "delivered"
            elif d.attempts >= MAX_ATTEMPTS:
                d.status = "failed"
            else:
                d.next_attempt_at = now + timedelta(minutes=BACKOFF_MINUTES[d.attempts - 1])
    return len(deliveries)
