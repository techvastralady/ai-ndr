"""Customer data protection (India's DPDP Act 2023): export and erase one customer's data, and retention purges.

Erase = anonymise, not delete: names, phones, emails, addresses, call transcripts and summaries are wiped, while counts
and outcomes stay so statistics and the audit trail keep working. The phone number is kept ONLY on the do-not-call list,
so a later import can never call that person again. Everything here is scoped to one brand (TenantRepository).
"""

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CallAttempt, CallTask, Customer, DeliveryAction, NdrEvent, OptOut, Order, Shipment
from app.models.enums import NdrStatus, TaskStatus
from app.tenancy.repository import TenantRepository

CLOSED = {NdrStatus.RESOLVED.value, NdrStatus.CANCELLED.value, NdrStatus.UNREACHABLE.value}
PERSONAL_ACTION_KEYS = ("new_address", "new_phone", "note")
DEFAULT_RETENTION_DAYS = 90


@dataclass
class EraseResult:
    customers: int = 0
    orders: int = 0
    calls: int = 0
    actions: int = 0
    tasks_cancelled: int = 0
    added_to_do_not_call: bool = False

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class PurgeResult:
    transcripts_cleared: int = 0
    customers_anonymised: int = 0
    details: dict[str, int] = field(default_factory=dict)


def _token(brand_id: uuid.UUID, phone: str) -> str:
    """Replaces an erased phone (keeps the per-brand unique constraint, reveals nothing)."""
    return "erased-" + hashlib.sha256(f"{brand_id}:{phone}".encode()).hexdigest()[:12]


async def _customers_by_phone(session: AsyncSession, brand_id: uuid.UUID, phone: str) -> list[Customer]:
    repo = TenantRepository(session, Customer, brand_id)
    return list(await repo.list(or_(Customer.phone == phone, Customer.alt_phone == phone), limit=50))


async def export_customer(session: AsyncSession, brand_id: uuid.UUID, phone: str) -> dict[str, Any]:
    """Everything this brand holds about the person with this phone number (empty lists if nothing)."""
    out: dict[str, Any] = {"phone": phone, "customers": [], "do_not_call": False}
    for c in await _customers_by_phone(session, brand_id, phone):
        cust: dict[str, Any] = {
            "name": c.name,
            "phone": c.phone,
            "alt_phone": c.alt_phone,
            "email": c.email,
            "preferred_language": c.preferred_language,
            "created_at": c.created_at.isoformat(),
            "orders": [],
        }
        for o in await TenantRepository(session, Order, brand_id).list(Order.customer_id == c.id, limit=500):
            ndrs = await TenantRepository(session, NdrEvent, brand_id).list(NdrEvent.order_id == o.id, limit=200)
            ships = await TenantRepository(session, Shipment, brand_id).list(Shipment.order_id == o.id, limit=50)
            order: dict[str, Any] = {
                "order_number": o.order_number,
                "amount": str(o.amount),
                "payment_mode": o.payment_mode,
                "address": {k: getattr(o, k) for k in ("address_line1", "address_line2", "city", "state", "pincode")},
                "items": o.items,
                "tracking_numbers": [s.awb for s in ships],
                "ndr_events": [],
            }
            for n in ndrs:
                calls = await TenantRepository(session, CallAttempt, brand_id).list(
                    CallAttempt.ndr_event_id == n.id, limit=100
                )
                actions = await TenantRepository(session, DeliveryAction, brand_id).list(
                    DeliveryAction.ndr_event_id == n.id, limit=100
                )
                order["ndr_events"].append(
                    {
                        "reason": n.reason_text,
                        "status": n.status,
                        "occurred_at": n.occurred_at.isoformat(),
                        "calls": [
                            {
                                "started_at": a.started_at.isoformat(),
                                "outcome": a.outcome,
                                "summary": a.summary,
                                "transcript": a.transcript,
                            }
                            for a in calls
                        ],
                        "delivery_requests": [{"type": d.action_type, "payload": d.payload} for d in actions],
                    }
                )
            cust["orders"].append(order)
        out["customers"].append(cust)
    out["do_not_call"] = await TenantRepository(session, OptOut, brand_id).first(OptOut.phone == phone) is not None
    return out


async def _anonymise(session: AsyncSession, brand_id: uuid.UUID, c: Customer, res: EraseResult) -> None:
    orders = await TenantRepository(session, Order, brand_id).list(Order.customer_id == c.id, limit=10_000)
    for o in orders:
        o.address_line1, o.address_line2, o.pincode = "", None, ""
        res.orders += 1
        ndrs = await TenantRepository(session, NdrEvent, brand_id).list(NdrEvent.order_id == o.id, limit=1_000)
        for n in ndrs:
            n.resolution_note = None
            for a in await TenantRepository(session, CallAttempt, brand_id).list(
                CallAttempt.ndr_event_id == n.id, limit=1_000
            ):
                a.transcript, a.summary, a.receiver_name = [], None, None
                res.calls += 1
            for d in await TenantRepository(session, DeliveryAction, brand_id).list(
                DeliveryAction.ndr_event_id == n.id, limit=1_000
            ):
                if any(k in (d.payload or {}) for k in PERSONAL_ACTION_KEYS):
                    d.payload = {k: v for k, v in d.payload.items() if k not in PERSONAL_ACTION_KEYS}
                    res.actions += 1
            for t in await TenantRepository(session, CallTask, brand_id).list(
                CallTask.ndr_event_id == n.id,
                CallTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]),
                limit=1_000,
            ):
                t.status, t.note, t.locked_until = TaskStatus.CANCELLED, "Customer data erased", None
                res.tasks_cancelled += 1
            if n.status not in CLOSED:
                n.status = NdrStatus.CANCELLED
    c.name, c.email, c.alt_phone, c.external_id = "", None, None, None
    c.phone = _token(brand_id, c.phone)
    res.customers += 1


async def erase_customer(session: AsyncSession, brand_id: uuid.UUID, phone: str) -> EraseResult:
    """A customer's request to erase their data. Their number stays only on the do-not-call list."""
    res = EraseResult()
    for c in await _customers_by_phone(session, brand_id, phone):
        await _anonymise(session, brand_id, c, res)
    optouts = TenantRepository(session, OptOut, brand_id)
    if await optouts.first(OptOut.phone == phone) is None:
        optouts.add(OptOut(phone=phone, source="erasure", reason="Data erased on request; kept only to never call"))
        res.added_to_do_not_call = True
    await session.flush()
    return res


async def purge_expired(
    session: AsyncSession, brand_id: uuid.UUID, *, now: datetime, retention_days: int = DEFAULT_RETENTION_DAYS
) -> PurgeResult:
    """Retention: clear call transcripts older than `retention_days`, and anonymise customers whose deliveries are
    all closed and untouched for that long (or who have no delivery problem at all and are that old)."""
    cutoff = now - timedelta(days=max(1, retention_days))
    res = PurgeResult()
    for a in await TenantRepository(session, CallAttempt, brand_id).list(CallAttempt.started_at < cutoff, limit=50_000):
        if a.transcript or a.summary or a.receiver_name:  # what the customer said, and who received the parcel
            a.transcript, a.summary, a.receiver_name = [], None, None
            res.transcripts_cleared += 1
    customers = await TenantRepository(session, Customer, brand_id).list(
        Customer.created_at < cutoff, ~Customer.phone.startswith("erased-"), limit=50_000
    )
    erase = EraseResult()
    for c in customers:
        orders = await TenantRepository(session, Order, brand_id).list(Order.customer_id == c.id, limit=10_000)
        recent = False
        for o in orders:
            for n in await TenantRepository(session, NdrEvent, brand_id).list(NdrEvent.order_id == o.id, limit=1_000):
                if n.status not in CLOSED or n.updated_at >= cutoff:
                    recent = True
                    break
            if recent or o.updated_at >= cutoff:
                recent = True
                break
        if not recent:
            await _anonymise(session, brand_id, c, erase)
    res.customers_anonymised = erase.customers
    res.details = erase.as_dict()
    await session.flush()
    return res
