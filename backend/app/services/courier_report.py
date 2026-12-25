"""Import a courier's NDR report (Delhivery) into NDR events that campaigns can call.

Each report row is matched to an order the brand's store already sent us (Shopify/Unicommerce/CSV) by waybill, then
by order number: that order carries the customer's name, phone and full address, which the courier report does not.
The matched order and customer are reused as they are (the report never blanks out the store's address or phone).
Rows without a match are imported only if the report itself has a phone column; otherwise they are reported back.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.reasons import reason_code_for
from app.integrations.delhivery_report import ReportRow
from app.integrations.reasons import classify_reason
from app.models import Campaign, Customer, NdrEvent, OptOut, Order, Shipment
from app.models.enums import CampaignStatus
from app.services import scheduler
from app.tenancy.repository import TenantRepository

SOURCE = "delhivery_report"
COURIER = "delhivery"
NO_MATCH = (
    "no order with a phone number matches this waybill or order number: connect your store (Shopify/Unicommerce) "
    "or add a phone column to the report"
)


@dataclass
class ReportResult:
    created: int = 0
    duplicates: int = 0
    enrolled: int = 0
    matched_by_awb: int = 0
    matched_by_order: int = 0
    from_report_phone: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    unmatched: list[dict[str, object]] = field(default_factory=list)
    ndr_ids: list[uuid.UUID] = field(default_factory=list)


async def import_report_rows(
    session: AsyncSession, brand_id: uuid.UUID, rows: list[ReportRow], *, now: datetime | None = None
) -> ReportResult:
    now = now or datetime.now(UTC)
    customers = TenantRepository(session, Customer, brand_id)
    orders = TenantRepository(session, Order, brand_id)
    shipments = TenantRepository(session, Shipment, brand_id)
    ndrs = TenantRepository(session, NdrEvent, brand_id)
    optouts = TenantRepository(session, OptOut, brand_id)
    active = list(
        await TenantRepository(session, Campaign, brand_id).list(
            Campaign.status == CampaignStatus.ACTIVE, Campaign.auto_enroll.is_(True)
        )
    )
    res = ReportResult()
    seen: set[str] = set()

    for row in rows:
        if row.skip_reason:
            res.skipped[row.skip_reason] += 1
            continue
        key = f"{SOURCE}|{COURIER}:{row.awb}|{row.attempt}"
        if key in seen or await ndrs.first(NdrEvent.dedupe_key == key):
            res.duplicates += 1
            continue
        seen.add(key)

        shipment = await shipments.first(Shipment.awb == row.awb)
        order = await orders.get(shipment.order_id) if shipment else None
        matched_by = "awb" if order is not None else None
        if order is None:
            order = await orders.first(
                or_(Order.order_number == row.order_number, Order.order_number == f"#{row.order_number}")
            )
            matched_by = "order" if order is not None else None
        customer = await customers.get(order.customer_id) if order else None

        if customer is None:
            if not row.phone:
                res.unmatched.append({"row": row.row, "errors": [NO_MATCH], "awb": row.awb})
                seen.discard(key)
                continue
            matched_by = "report_phone"
            customer = await customers.first(Customer.phone == row.phone) or customers.add(
                Customer(phone=row.phone, name=row.name)
            )
            await session.flush()
            order = orders.add(
                Order(
                    source=SOURCE,
                    external_id=row.order_number,
                    order_number=row.order_number,
                    customer_id=customer.id,
                    amount=row.amount,
                    payment_mode=row.payment_mode,
                    city=row.city,
                    state=row.state,
                    pincode=row.pincode,
                )
            )
            await session.flush()
        assert order is not None

        if row.amount > 0:  # the courier's COD amount is what the rider collects: say that on the call
            order.amount, order.payment_mode = row.amount, row.payment_mode
        if shipment is None:
            shipment = shipments.add(Shipment(order_id=order.id, courier=COURIER, awb=row.awb))
        shipment.status = "ndr"
        await session.flush()
        # the same parcel and attempt may already have come in from the store or a courier webhook
        if await ndrs.first(NdrEvent.shipment_id == shipment.id, NdrEvent.attempt_number == row.attempt):
            res.duplicates += 1
            continue

        reason = classify_reason(row.reason_text)
        ndr = ndrs.add(
            NdrEvent(
                order_id=order.id,
                shipment_id=shipment.id,
                source=SOURCE,
                dedupe_key=key,
                reason=reason.value,
                reason_text=row.reason_text,
                reason_code=reason_code_for(reason, row.reason_text),
                attempt_number=row.attempt,
                occurred_at=row.occurred_at or now,
            )
        )
        await session.flush()
        res.created += 1
        res.ndr_ids.append(ndr.id)
        if matched_by == "awb":
            res.matched_by_awb += 1
        elif matched_by == "order":
            res.matched_by_order += 1
        else:
            res.from_report_phone += 1
        opted_out = await optouts.first(OptOut.phone == customer.phone) is not None
        for camp in active:
            if await scheduler.enroll(session, camp, ndr, now=now, opted_out=opted_out):
                res.enrolled += 1
    return res
