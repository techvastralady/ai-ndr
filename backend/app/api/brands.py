from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select

from app.api.deps import BrandContext, CurrentUser, SessionDep, SuperAdmin, brand_access, client_ip
from app.core.errors import Conflict, Forbidden
from app.core.rbac import Permission
from app.db.session import set_tenant
from app.models import Brand, CallAttempt, DeliveryAction, Membership, NdrEvent
from app.models.enums import ActionStatus, ActionType, CallStatus, Intent, NdrStatus
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate, OverviewMetrics
from app.services import audit

router = APIRouter(prefix="/brands", tags=["brands"])
RECOVERY_ACTIONS = [ActionType.REATTEMPT, ActionType.RESCHEDULE, ActionType.UPDATE_ADDRESS, ActionType.UPDATE_PHONE]


@router.get("", response_model=list[BrandOut])
async def list_brands(user: CurrentUser, session: SessionDep) -> list[Brand]:
    q = select(Brand).order_by(Brand.name)
    if not user.is_super_admin:
        q = q.join(Membership, Membership.brand_id == Brand.id).where(Membership.user_id == user.id)
    return list((await session.execute(q)).scalars().all())


@router.post("", response_model=BrandOut, status_code=status.HTTP_201_CREATED)
async def create_brand(body: BrandCreate, request: Request, user: SuperAdmin, session: SessionDep) -> Brand:
    if await session.scalar(select(Brand).where(Brand.slug == body.slug)):
        raise Conflict("A brand with this slug already exists")
    brand = Brand(**body.model_dump())
    session.add(brand)
    await session.flush()
    await set_tenant(session, brand.id)
    audit.record(
        session,
        "brand.created",
        brand_id=brand.id,
        actor_user_id=user.id,
        resource_type="brand",
        resource_id=brand.id,
        ip=client_ip(request),
        details={"slug": brand.slug},
    )
    await session.commit()
    return brand


@router.get("/{brand_id}", response_model=BrandOut)
async def get_brand(ctx: Annotated[BrandContext, Depends(brand_access(Permission.BRAND_VIEW))]) -> Brand:
    return ctx.brand


@router.patch("/{brand_id}", response_model=BrandOut)
async def update_brand(
    body: BrandUpdate,
    request: Request,
    session: SessionDep,
    ctx: Annotated[BrandContext, Depends(brand_access(Permission.BRAND_MANAGE))],
) -> Brand:
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and not ctx.user.is_super_admin:
        raise Forbidden("Only a super admin can change brand status")
    for k, v in changes.items():
        setattr(ctx.brand, k, v)
    audit.record(
        session,
        "brand.updated",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="brand",
        resource_id=ctx.brand_id,
        ip=client_ip(request),
        details={"fields": sorted(changes)},
    )
    await session.commit()
    return ctx.brand


@router.get("/{brand_id}/overview", response_model=OverviewMetrics)
async def overview(
    ctx: Annotated[BrandContext, Depends(brand_access(Permission.BRAND_VIEW))], session: SessionDep
) -> OverviewMetrics:
    """Computed from stored records only. Metrics we cannot measure yet stay null (shown as a dash)."""
    b = ctx.brand_id

    async def count(*where: Any) -> int:
        return int(await session.scalar(select(func.count()).select_from(NdrEvent).where(*where)) or 0)

    total_ndr = await count(NdrEvent.brand_id == b)
    by_status: dict[str, int] = {
        k: v
        for k, v in (
            await session.execute(
                select(CallAttempt.status, func.count()).where(CallAttempt.brand_id == b).group_by(CallAttempt.status)
            )
        ).all()
    }
    by_intent: dict[str, int] = {
        k: v
        for k, v in (
            await session.execute(
                select(CallAttempt.intent, func.count())
                .where(CallAttempt.brand_id == b, CallAttempt.intent.is_not(None))
                .group_by(CallAttempt.intent)
            )
        ).all()
        if k
    }
    avg_duration = await session.scalar(
        select(func.avg(CallAttempt.duration_seconds)).where(
            CallAttempt.brand_id == b, CallAttempt.status == CallStatus.ANSWERED.value
        )
    )
    # Recovery = the courier/OMS CONFIRMED a delivery-saving action (not refusals, not mere call outcomes).
    recovered = int(
        await session.scalar(
            select(func.count(func.distinct(DeliveryAction.ndr_event_id))).where(
                DeliveryAction.brand_id == b,
                DeliveryAction.status == ActionStatus.CONFIRMED,
                DeliveryAction.action_type.in_(RECOVERY_ACTIONS),
            )
        )
        or 0
    )
    escalated = await count(NdrEvent.brand_id == b, NdrEvent.status == NdrStatus.ESCALATED)
    return OverviewMetrics(
        data_available=total_ndr > 0,
        total_ndr_orders=total_ndr,
        calls_attempted=sum(by_status.values()),
        calls_connected=by_status.get(CallStatus.ANSWERED.value, 0),
        calls_not_answered=by_status.get(CallStatus.NO_ANSWER.value, 0) + by_status.get(CallStatus.BUSY.value, 0),
        successful_confirmations=by_intent.get(Intent.CUSTOMER_CONFIRMED_DELIVERY.value, 0),
        reschedule_requests=by_intent.get(Intent.RESCHEDULE_DELIVERY.value, 0),
        refusal_cases=by_intent.get(Intent.DELIVERY_REFUSED.value, 0),
        human_escalations=escalated,
        average_call_duration_seconds=float(avg_duration) if avg_duration is not None else None,
        # Intent accuracy needs human-labelled calls (Phase 6); costs need real provider pricing (Phase 8).
        intent_accuracy=None,
        cost_per_connected_call_inr=None,
        cost_per_resolved_ndr_inr=None,
        recovery_rate=round(recovered / total_ndr, 4) if total_ndr else None,
    )
