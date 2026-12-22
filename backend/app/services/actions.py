"""Delivery actions (reattempt, reschedule, address change...) sent to the courier/OMS through its adapter.

Rule: an NDR is only marked resolved when the adapter returns CONFIRMED. Anything else stays visible for humans.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.integrations.base import IntegrationAdapter, LiveModeBlocked
from app.integrations.registry import build_adapter
from app.integrations.schemas import ActionRequest, ActionResult, NormalizedAddress
from app.models import DeliveryAction, IntegrationConfig, NdrEvent, Shipment
from app.models.enums import ActionStatus, ActionType, NdrStatus
from app.services import audit, webhooks_out
from app.tenancy.repository import TenantRepository


async def _adapter_for(
    session: AsyncSession, settings: Settings, ndr: NdrEvent
) -> tuple[str, IntegrationAdapter | None]:
    repo = TenantRepository(session, IntegrationConfig, ndr.brand_id)
    cfg = await repo.get(ndr.integration_id) if ndr.integration_id else None
    if cfg is None or not cfg.enabled:
        defaults = [
            c for c in await repo.list(IntegrationConfig.enabled.is_(True)) if c.settings.get("default_for_actions")
        ]
        cfg = defaults[0] if defaults else None
    if cfg is None:
        return "manual", None
    return f"{cfg.provider}:{cfg.name}", build_adapter(cfg, settings)


async def request_action(
    session: AsyncSession,
    settings: Settings,
    ndr: NdrEvent,
    action_type: ActionType,
    *,
    preferred_date: date | None = None,
    new_address: dict[str, Any] | None = None,
    new_phone: str | None = None,
    note: str | None = None,
    user_id: uuid.UUID | None = None,
    via: str = "dashboard",
) -> DeliveryAction:
    shipment = await session.get(Shipment, ndr.shipment_id) if ndr.shipment_id else None
    adapter_name, adapter = await _adapter_for(session, settings, ndr)
    payload: dict[str, Any] = {
        "preferred_date": preferred_date.isoformat() if preferred_date else None,
        "new_address": new_address,
        "new_phone": new_phone,
        "note": note,
    }
    action = TenantRepository(session, DeliveryAction, ndr.brand_id).add(
        DeliveryAction(
            ndr_event_id=ndr.id,
            action_type=action_type.value,
            payload=payload,
            adapter=adapter_name,
            requested_by_user_id=user_id,
            requested_via=via,
        )
    )

    if adapter is None:
        result = ActionResult(
            status=ActionStatus.PENDING,
            message="No courier/OMS integration handles actions for this NDR; do it manually",
        )
    else:
        req = ActionRequest(
            action_type=action_type,
            order_external_id=ndr.order.external_id,
            awb=shipment.awb if shipment else None,
            courier=shipment.courier if shipment else None,
            preferred_date=preferred_date,
            new_address=NormalizedAddress(**new_address) if new_address else None,
            new_phone=new_phone,
            note=note,
        )
        try:
            result = await adapter.submit_action(req)
        except LiveModeBlocked as exc:
            result = ActionResult(status=ActionStatus.FAILED, message=str(exc))

    action.status = result.status.value
    action.result_message = result.message[:500]
    action.external_ref = result.external_ref
    if result.status == ActionStatus.CONFIRMED:
        action.confirmed_at = datetime.now(UTC)
        ndr.status = NdrStatus.RESOLVED
        ndr.resolution_note = result.message[:500]
    elif result.status in (ActionStatus.PENDING, ActionStatus.SUBMITTED):
        ndr.status = NdrStatus.ACTION_PENDING
    else:
        ndr.status = NdrStatus.ESCALATED
        ndr.resolution_note = f"{action_type.value}: {result.message}"[:500]
    if preferred_date:
        ndr.preferred_date = preferred_date
    await session.flush()
    audit.record(
        session,
        "ndr.action_requested",
        brand_id=ndr.brand_id,
        actor_user_id=user_id,
        resource_type="ndr_event",
        resource_id=ndr.id,
        details={"action": action_type.value, "status": action.status, "adapter": adapter_name, "via": via},
    )
    await webhooks_out.enqueue(
        session,
        ndr.brand_id,
        "ndr.action_updated",
        {
            "ndr_event_id": str(ndr.id),
            "order_external_id": ndr.order.external_id,
            "action": action_type.value,
            "status": action.status,
            "message": action.result_message,
            "ndr_status": ndr.status,
        },
    )
    return action
