"""Turn normalized NDRs from any source into customers, orders, shipments, NDR events and queued call tasks."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.reasons import reason_code_for
from app.integrations.schemas import NormalizedNdr
from app.models import Campaign, Customer, NdrEvent, OptOut, Order, Shipment
from app.models.enums import CampaignStatus
from app.services import scheduler
from app.tenancy.repository import TenantRepository


@dataclass
class IngestResult:
    created: int = 0
    duplicates: int = 0
    ndr_ids: list[uuid.UUID] = field(default_factory=list)
    enrolled: int = 0


async def ingest_ndrs(
    session: AsyncSession,
    brand_id: uuid.UUID,
    items: list[NormalizedNdr],
    *,
    source: str,
    integration_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> IngestResult:
    now = now or datetime.now(UTC)
    customers = TenantRepository(session, Customer, brand_id)
    orders = TenantRepository(session, Order, brand_id)
    shipments = TenantRepository(session, Shipment, brand_id)
    ndrs = TenantRepository(session, NdrEvent, brand_id)
    campaigns = TenantRepository(session, Campaign, brand_id)
    optouts = TenantRepository(session, OptOut, brand_id)

    active = list(await campaigns.list(Campaign.status == CampaignStatus.ACTIVE, Campaign.auto_enroll.is_(True)))
    result = IngestResult()
    seen: set[str] = set()

    for item in items:
        key = item.dedupe_key(source)
        if key in seen or await ndrs.first(NdrEvent.dedupe_key == key):
            result.duplicates += 1
            continue
        seen.add(key)

        c = await customers.first(Customer.phone == item.customer.phone)
        if c is None:
            c = customers.add(Customer(phone=item.customer.phone, is_synthetic=item.is_synthetic))
        c.name = item.customer.name or c.name or ""
        c.alt_phone = item.customer.alt_phone or c.alt_phone
        c.email = item.customer.email or c.email
        c.preferred_language = item.customer.preferred_language or c.preferred_language
        c.external_id = item.customer.external_id or c.external_id
        await session.flush()

        o = await orders.first(Order.source == source, Order.external_id == item.order.external_id)
        if o is None:
            o = orders.add(
                Order(
                    source=source,
                    external_id=item.order.external_id,
                    customer_id=c.id,
                    order_number=item.order.order_number,
                )
            )
        a = item.order.address
        o.customer_id, o.order_number = c.id, item.order.order_number or o.order_number
        o.amount, o.currency, o.payment_mode = item.order.amount, item.order.currency, item.order.payment_mode
        o.address_line1, o.address_line2, o.city, o.state, o.pincode = a.line1, a.line2, a.city, a.state, a.pincode
        o.items = item.order.items or o.items or []
        o.placed_at = item.order.placed_at or o.placed_at
        await session.flush()

        s = None
        if item.shipment:
            s = await shipments.first(Shipment.courier == item.shipment.courier, Shipment.awb == item.shipment.awb)
            if s is None:
                s = shipments.add(Shipment(order_id=o.id, courier=item.shipment.courier, awb=item.shipment.awb))
            s.status = "ndr"
            await session.flush()

        ndr = ndrs.add(
            NdrEvent(
                order_id=o.id,
                shipment_id=s.id if s else None,
                source=source,
                integration_id=integration_id,
                dedupe_key=key,
                reason=item.reason.value,
                courier_reason_code=item.courier_reason_code,
                reason_text=item.reason_text,
                reason_code=reason_code_for(item.reason, item.reason_text or item.courier_reason_code),
                attempt_number=item.attempt_number,
                occurred_at=item.occurred_at,
            )
        )
        await session.flush()
        result.created += 1
        result.ndr_ids.append(ndr.id)

        opted_out = await optouts.first(OptOut.phone == c.phone) is not None
        for camp in active:
            if await scheduler.enroll(session, camp, ndr, now=now, opted_out=opted_out):
                result.enrolled += 1
    return result
