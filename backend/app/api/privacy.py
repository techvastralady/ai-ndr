"""Customer data requests (DPDP Act 2023): export or erase one customer's data, and run the retention purge now.

Brand admins only (settings:manage), always scoped to one brand, every action written to the audit log."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.agent.kit import get_kit
from app.api.deps import BrandContext, SessionDep, brand_access, client_ip
from app.core.errors import AppError
from app.core.phone import mask_phone, normalize_phone
from app.core.rbac import Permission
from app.models import Brand
from app.services import audit, brand_settings, privacy

router = APIRouter(prefix="/brands/{brand_id}/privacy", tags=["privacy"])
Admin = Annotated[BrandContext, Depends(brand_access(Permission.SETTINGS_MANAGE))]


def _phone(raw: str) -> str:
    phone = normalize_phone(raw)
    if not phone:
        raise AppError("Not a valid phone number")
    return phone


class EraseIn(BaseModel):
    phone: str
    confirm: Literal["ERASE"]  # typed on purpose: erasing cannot be undone


@router.get("/customer")
async def export_customer(
    request: Request, ctx: Admin, session: SessionDep, phone: Annotated[str, Query(min_length=6)]
) -> dict[str, Any]:
    """Everything held about this phone number, for the customer's access request."""
    p = _phone(phone)
    data = await privacy.export_customer(session, ctx.brand_id, p)
    audit.record(
        session,
        "privacy.customer_exported",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="customer",
        ip=client_ip(request),
        details={"phone": mask_phone(p), "customers": len(data["customers"])},
    )
    await session.commit()
    return data


@router.post("/customer/erase")
async def erase_customer(request: Request, body: EraseIn, ctx: Admin, session: SessionDep) -> dict[str, Any]:
    """Anonymise this customer's data and stop all calls to them (their number stays only on do-not-call)."""
    p = _phone(body.phone)
    res = await privacy.erase_customer(session, ctx.brand_id, p)
    audit.record(
        session,
        "privacy.customer_erased",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="customer",
        ip=client_ip(request),
        details={"phone": mask_phone(p), **res.as_dict()},
    )
    await session.commit()
    return res.as_dict()


@router.post("/purge")
async def purge_now(request: Request, ctx: Admin, session: SessionDep) -> dict[str, Any]:
    """Run the retention purge now (it also runs once a day in the worker)."""
    brand = await session.get(Brand, ctx.brand_id)
    if brand is None:
        raise AppError("Brand not found")
    bs = await brand_settings.get_or_create(session, ctx.brand_id)
    days = brand_settings.retention_days(brand_settings.effective_agent_settings(brand, bs, get_kit().settings))
    res = await privacy.purge_expired(session, ctx.brand_id, now=datetime.now(UTC), retention_days=days)
    out = {
        "retention_days": days,
        "transcripts_cleared": res.transcripts_cleared,
        "customers_anonymised": res.customers_anonymised,
    }
    audit.record(
        session,
        "privacy.purge_run",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="brand",
        resource_id=ctx.brand_id,
        ip=client_ip(request),
        details=out,
    )
    await session.commit()
    return out
