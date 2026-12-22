import uuid
from datetime import UTC, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select

from app.api.deps import BrandContext, SessionDep, SettingsDep, brand_access, client_ip
from app.core.errors import AppError, Conflict
from app.core.rbac import Permission
from app.models import CallAttempt, CallTask, Campaign, NdrEvent, OptOut
from app.models.enums import CampaignStatus, NdrStatus
from app.schemas.ndr import (
    CampaignCreate,
    CampaignOut,
    CampaignStats,
    CampaignUpdate,
    CampaignWithStats,
    TaskOut,
    TickOut,
)
from app.services import audit, brand_settings, scheduler
from app.telephony.registry import get_provider
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/campaigns", tags=["campaigns"])
View = Annotated[BrandContext, Depends(brand_access(Permission.CALLS_VIEW))]
Manage = Annotated[BrandContext, Depends(brand_access(Permission.CAMPAIGNS_MANAGE))]


async def _stats(session: SessionDep, ctx: BrandContext, c: Campaign) -> CampaignStats:
    rows = await session.execute(
        select(CallTask.status, func.count()).where(CallTask.campaign_id == c.id).group_by(CallTask.status)
    )
    stats = CampaignStats(**{s: n for s, n in rows.all() if s in CampaignStats.model_fields})
    tz = ZoneInfo(ctx.brand.timezone)
    midnight = datetime.combine(datetime.now(tz).date(), time(0), tzinfo=tz).astimezone(UTC)
    stats.calls_today = int(
        await session.scalar(
            select(func.count())
            .select_from(CallAttempt)
            .join(CallTask, CallTask.id == CallAttempt.call_task_id)
            .where(CallTask.campaign_id == c.id, CallAttempt.started_at >= midnight)
        )
        or 0
    )
    return stats


def _check_window(start: str, end: str) -> None:
    try:
        scheduler.validate_window(start, end)
    except ValueError as exc:
        raise AppError(str(exc)) from exc


@router.get("", response_model=list[CampaignWithStats])
async def list_campaigns(ctx: View, session: SessionDep) -> list[CampaignWithStats]:
    rows = await TenantRepository(session, Campaign, ctx.brand_id).list(
        Campaign.status != CampaignStatus.ARCHIVED, order_by=Campaign.created_at.desc()
    )
    return [
        CampaignWithStats(**CampaignOut.model_validate(c).model_dump(), stats=await _stats(session, ctx, c))
        for c in rows
    ]


@router.post("", response_model=CampaignOut, status_code=status.HTTP_201_CREATED)
async def create_campaign(body: CampaignCreate, request: Request, ctx: Manage, session: SessionDep) -> Campaign:
    bs = await brand_settings.get_or_create(session, ctx.brand_id)
    data = body.model_dump(mode="json")
    window = (bs.agent or {}).get("calling_window")
    if window and not ({"window_start", "window_end"} & body.model_fields_set):
        data["window_start"], data["window_end"] = window.split("-")  # the brand's default calling window
    if data.get("language") and data["language"] not in brand_settings.enabled_languages(ctx.brand, bs):
        raise AppError("That language is not enabled for this brand (Languages page)")
    _check_window(data["window_start"], data["window_end"])
    c = TenantRepository(session, Campaign, ctx.brand_id).add(Campaign(**data, created_by=ctx.user.id))
    await session.flush()
    audit.record(
        session,
        "campaign.created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="campaign",
        resource_id=c.id,
        ip=client_ip(request),
        details={"name": c.name},
    )
    await session.commit()
    return c


@router.patch("/{campaign_id}", response_model=CampaignOut)
async def update_campaign(
    campaign_id: uuid.UUID, body: CampaignUpdate, request: Request, ctx: Manage, session: SessionDep
) -> Campaign:
    c = await TenantRepository(session, Campaign, ctx.brand_id).get_or_404(campaign_id)
    changes = body.model_dump(exclude_unset=True)
    _check_window(changes.get("window_start", c.window_start), changes.get("window_end", c.window_end))
    for k, v in changes.items():
        setattr(c, k, v)
    audit.record(
        session,
        "campaign.updated",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="campaign",
        resource_id=c.id,
        ip=client_ip(request),
        details={"fields": sorted(changes)},
    )
    await session.commit()
    return c


async def _set_status(
    campaign_id: uuid.UUID, new: CampaignStatus, request: Request, ctx: BrandContext, session: SessionDep
) -> Campaign:
    c = await TenantRepository(session, Campaign, ctx.brand_id).get_or_404(campaign_id)
    if c.status == CampaignStatus.ARCHIVED:
        raise Conflict("Campaign is archived")
    old, c.status = c.status, new.value
    if new == CampaignStatus.ACTIVE:
        # Enrol NDRs that are waiting (new) and match the campaign's reasons.
        now = datetime.now(UTC)
        optouts = {o.phone for o in await TenantRepository(session, OptOut, ctx.brand_id).list(limit=100000)}
        for n in await TenantRepository(session, NdrEvent, ctx.brand_id).list(
            NdrEvent.status.in_([NdrStatus.NEW, NdrStatus.QUEUED]), limit=5000
        ):
            await scheduler.enroll(session, c, n, now=now, opted_out=n.order.customer.phone in optouts)
    audit.record(
        session,
        "campaign.status_changed",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="campaign",
        resource_id=c.id,
        ip=client_ip(request),
        details={"from": old, "to": new.value},
    )
    await session.commit()
    return c


@router.post("/{campaign_id}/activate", response_model=CampaignOut)
async def activate(campaign_id: uuid.UUID, request: Request, ctx: Manage, session: SessionDep) -> Campaign:
    return await _set_status(campaign_id, CampaignStatus.ACTIVE, request, ctx, session)


@router.post("/{campaign_id}/pause", response_model=CampaignOut)
async def pause(campaign_id: uuid.UUID, request: Request, ctx: Manage, session: SessionDep) -> Campaign:
    return await _set_status(campaign_id, CampaignStatus.PAUSED, request, ctx, session)


@router.post("/{campaign_id}/archive", response_model=CampaignOut)
async def archive(campaign_id: uuid.UUID, request: Request, ctx: Manage, session: SessionDep) -> Campaign:
    return await _set_status(campaign_id, CampaignStatus.ARCHIVED, request, ctx, session)


@router.get("/{campaign_id}/tasks", response_model=list[TaskOut])
async def list_tasks(
    campaign_id: uuid.UUID,
    ctx: View,
    session: SessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[TaskOut]:
    await TenantRepository(session, Campaign, ctx.brand_id).get_or_404(campaign_id)
    repo = TenantRepository(session, CallTask, ctx.brand_id)
    where = [CallTask.campaign_id == campaign_id] + ([CallTask.status == status_filter] if status_filter else [])
    out = []
    for t in await repo.list(*where, order_by=CallTask.next_attempt_at, limit=limit):
        n = await session.get(NdrEvent, t.ndr_event_id)
        assert n is not None
        out.append(
            TaskOut(
                id=t.id,
                ndr_event_id=t.ndr_event_id,
                order_number=n.order.order_number,
                customer_name=n.order.customer.name,
                status=t.status,
                attempt_count=t.attempt_count,
                next_attempt_at=t.next_attempt_at,
                last_call_status=t.last_call_status,
                note=t.note,
            )
        )
    return out


@router.post("/{campaign_id}/run-now", response_model=TickOut)
async def run_now(
    campaign_id: uuid.UUID,
    request: Request,
    ctx: Manage,
    session: SessionDep,
    settings: SettingsDep,
    ignore_window: bool = False,
) -> TickOut:
    """Run one scheduler pass immediately (mock provider only may ignore the calling window, for demos)."""
    c = await TenantRepository(session, Campaign, ctx.brand_id).get_or_404(campaign_id)
    provider = get_provider(settings)
    if ignore_window and provider.name != "mock":
        raise AppError("ignore_window is only allowed with the mock telephony provider")
    r = await scheduler.run_campaign_tick(session, settings, c, provider, ignore_window=ignore_window)
    audit.record(
        session,
        "campaign.run_now",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="campaign",
        resource_id=c.id,
        ip=client_ip(request),
        details={"claimed": r.claimed, "provider": provider.name, "ignore_window": ignore_window},
    )
    await session.commit()
    return TickOut(
        reason=r.reason,
        claimed=r.claimed,
        answered=r.answered,
        retry_scheduled=r.retry_scheduled,
        exhausted=r.exhausted,
        skipped=r.skipped,
    )
