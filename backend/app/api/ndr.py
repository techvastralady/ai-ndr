"""Orders, NDR events, delivery actions, CSV import and opt-outs."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import or_, select

from app.api.deps import BrandContext, SessionDep, SettingsDep, brand_access, client_ip
from app.core.errors import AppError, Conflict
from app.core.phone import mask_phone, normalize_phone
from app.core.rbac import Permission
from app.integrations.csv_import import parse_csv, template_csv
from app.models import CallAttempt, CallTask, Customer, DeliveryAction, ImportJob, NdrEvent, OptOut, Order
from app.models.enums import NdrStatus, TaskStatus
from app.schemas.ndr import (
    ActionCreate,
    CallAttemptOut,
    CustomerOut,
    DeliveryActionOut,
    ImportReport,
    NdrDetail,
    NdrOut,
    OptOutIn,
    OptOutOut,
    OrderDetail,
    OrderOut,
)
from app.services import actions, audit
from app.services.ingest import ingest_ndrs
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}", tags=["orders & ndr"])
View = Annotated[BrandContext, Depends(brand_access(Permission.ORDERS_VIEW))]
Manage = Annotated[BrandContext, Depends(brand_access(Permission.ORDERS_MANAGE))]


def _phone(ctx: BrandContext, phone: str) -> str:
    # Only roles that act on NDRs see full numbers; analysts see masked ones.
    full = ctx.has(Permission.ORDERS_MANAGE) or ctx.has(Permission.CALLS_MANAGE)
    return phone if full else mask_phone(phone)


def _customer(ctx: BrandContext, c: Customer) -> CustomerOut:
    return CustomerOut(
        id=c.id,
        name=c.name,
        phone=_phone(ctx, c.phone),
        preferred_language=c.preferred_language,
        is_synthetic=c.is_synthetic,
    )


def _order(ctx: BrandContext, o: Order) -> OrderOut:
    return OrderOut(
        id=o.id,
        source=o.source,
        external_id=o.external_id,
        order_number=o.order_number,
        amount=o.amount,
        currency=o.currency,
        payment_mode=o.payment_mode,
        city=o.city,
        state=o.state,
        pincode=o.pincode,
        customer=_customer(ctx, o.customer),
        created_at=o.created_at,
    )


def _ndr(ctx: BrandContext, n: NdrEvent) -> NdrOut:
    o = n.order
    return NdrOut(
        id=n.id,
        order_id=o.id,
        order_number=o.order_number,
        customer_name=o.customer.name,
        customer_phone=_phone(ctx, o.customer.phone),
        city=o.city,
        payment_mode=o.payment_mode,
        amount=o.amount,
        source=n.source,
        reason=n.reason,
        reason_text=n.reason_text,
        attempt_number=n.attempt_number,
        occurred_at=n.occurred_at,
        status=n.status,
        resolution_intent=n.resolution_intent,
        resolution_note=n.resolution_note,
        preferred_date=n.preferred_date,
    )


@router.get("/orders", response_model=list[OrderOut])
async def list_orders(
    ctx: View,
    session: SessionDep,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderOut]:
    repo = TenantRepository(session, Order, ctx.brand_id)
    where = []
    if q:
        like = f"%{q.strip()}%"
        where.append(
            or_(
                Order.order_number.ilike(like),
                Order.external_id.ilike(like),
                Order.customer.has(Customer.name.ilike(like)),
            )
        )
    rows = await repo.list(*where, order_by=Order.created_at.desc(), limit=limit, offset=offset)
    return [_order(ctx, o) for o in rows]


@router.get("/orders/{order_id}", response_model=OrderDetail)
async def get_order(order_id: uuid.UUID, ctx: View, session: SessionDep) -> OrderDetail:
    o = await TenantRepository(session, Order, ctx.brand_id).get_or_404(order_id)
    return OrderDetail(
        **_order(ctx, o).model_dump(),
        address_line1=o.address_line1,
        address_line2=o.address_line2,
        items=o.items,
        placed_at=o.placed_at,
    )


@router.get("/ndr-events", response_model=list[NdrOut])
async def list_ndrs(
    ctx: View,
    session: SessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[NdrOut]:
    repo = TenantRepository(session, NdrEvent, ctx.brand_id)
    where = [NdrEvent.status == status_filter] if status_filter else []
    rows = await repo.list(*where, order_by=NdrEvent.occurred_at.desc(), limit=limit, offset=offset)
    return [_ndr(ctx, n) for n in rows]


@router.get("/ndr-events/{ndr_id}", response_model=NdrDetail)
async def get_ndr(ndr_id: uuid.UUID, ctx: View, session: SessionDep) -> NdrDetail:
    n = await TenantRepository(session, NdrEvent, ctx.brand_id).get_or_404(ndr_id)
    acts = await TenantRepository(session, DeliveryAction, ctx.brand_id).list(
        DeliveryAction.ndr_event_id == n.id, order_by=DeliveryAction.created_at.desc()
    )
    calls = await TenantRepository(session, CallAttempt, ctx.brand_id).list(
        CallAttempt.ndr_event_id == n.id, order_by=CallAttempt.started_at.desc()
    )
    return NdrDetail(
        **_ndr(ctx, n).model_dump(),
        actions=[DeliveryActionOut.model_validate(a) for a in acts],
        calls=[CallAttemptOut.model_validate(c) for c in calls],
    )


@router.post("/ndr-events/{ndr_id}/actions", response_model=DeliveryActionOut, status_code=status.HTTP_201_CREATED)
async def create_action(
    ndr_id: uuid.UUID, body: ActionCreate, ctx: Manage, session: SessionDep, settings: SettingsDep
) -> DeliveryAction:
    n = await TenantRepository(session, NdrEvent, ctx.brand_id).get_or_404(ndr_id)
    if n.status == NdrStatus.RESOLVED:
        raise Conflict("This NDR is already resolved")
    if body.action_type == "reschedule" and not body.preferred_date:
        raise AppError("preferred_date is required for reschedule")
    if body.action_type == "update_address" and not body.new_address:
        raise AppError("new_address is required for update_address")
    new_phone = normalize_phone(body.new_phone) if body.new_phone else None
    if body.action_type == "update_phone" and not new_phone:
        raise AppError("A valid new_phone is required for update_phone")
    action = await actions.request_action(
        session,
        settings,
        n,
        body.action_type,
        preferred_date=body.preferred_date,
        new_address=body.new_address.model_dump() if body.new_address else None,
        new_phone=new_phone,
        note=body.note,
        user_id=ctx.user.id,
        via="dashboard",
    )
    # A resolved NDR no longer needs calls.
    if n.status == NdrStatus.RESOLVED:
        for t in await TenantRepository(session, CallTask, ctx.brand_id).list(
            CallTask.ndr_event_id == n.id, CallTask.status == TaskStatus.PENDING
        ):
            t.status, t.note = TaskStatus.CANCELLED, "NDR resolved from dashboard"
    await session.commit()
    return action


@router.get("/imports/template.csv", response_class=PlainTextResponse)
async def csv_template(ctx: View) -> PlainTextResponse:
    return PlainTextResponse(
        template_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="ndr_import_template.csv"'},
    )


@router.post("/imports/csv", response_model=ImportReport, status_code=status.HTTP_201_CREATED)
async def import_csv(
    request: Request, ctx: Manage, session: SessionDep, file: Annotated[UploadFile, File()]
) -> ImportReport:
    data = await file.read(5 * 1024 * 1024 + 1)
    good, bad = parse_csv(data)
    result = await ingest_ndrs(session, ctx.brand_id, [n for _, n in good], source="csv")
    errors = [e.model_dump() for e in bad][:500]
    job = TenantRepository(session, ImportJob, ctx.brand_id).add(
        ImportJob(
            source="csv",
            filename=(file.filename or "")[:200],
            total_rows=len(good) + len(bad),
            created_count=result.created,
            duplicate_count=result.duplicates,
            error_count=len(bad),
            errors=errors,
            created_by=ctx.user.id,
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    audit.record(
        session,
        "ndr.csv_imported",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="import",
        resource_id=job.id,
        ip=client_ip(request),
        details={"created": result.created, "duplicates": result.duplicates, "errors": len(bad)},
    )
    await session.commit()
    return ImportReport(
        import_id=job.id,
        total_rows=job.total_rows,
        created=result.created,
        duplicates=result.duplicates,
        error_count=len(bad),
        enrolled=result.enrolled,
        errors=errors,
    )


@router.get("/opt-outs", response_model=list[OptOutOut])
async def list_opt_outs(ctx: View, session: SessionDep) -> list[OptOutOut]:
    rows = await TenantRepository(session, OptOut, ctx.brand_id).list(order_by=OptOut.created_at.desc(), limit=500)
    return [
        OptOutOut(id=r.id, phone=_phone(ctx, r.phone), reason=r.reason, source=r.source, created_at=r.created_at)
        for r in rows
    ]


@router.post("/opt-outs", response_model=OptOutOut, status_code=status.HTTP_201_CREATED)
async def add_opt_out(body: OptOutIn, request: Request, ctx: Manage, session: SessionDep) -> OptOutOut:
    phone = normalize_phone(body.phone)
    if not phone:
        raise AppError("Not a valid phone number")
    repo = TenantRepository(session, OptOut, ctx.brand_id)
    if await repo.first(OptOut.phone == phone):
        raise Conflict("Number is already opted out")
    row = repo.add(OptOut(phone=phone, reason=body.reason, source="dashboard"))
    # Stop any pending calls to this number immediately.
    pending = await session.execute(
        select(CallTask)
        .join(NdrEvent, NdrEvent.id == CallTask.ndr_event_id)
        .join(Order, Order.id == NdrEvent.order_id)
        .join(Customer, Customer.id == Order.customer_id)
        .where(CallTask.brand_id == ctx.brand_id, CallTask.status == TaskStatus.PENDING, Customer.phone == phone)
    )
    for t in pending.scalars():
        t.status, t.note = TaskStatus.SKIPPED, "Customer has opted out of calls"
    await session.flush()
    audit.record(
        session,
        "optout.added",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="opt_out",
        resource_id=row.id,
        ip=client_ip(request),
        details={"phone": mask_phone(phone)},
    )
    await session.commit()
    return OptOutOut(id=row.id, phone=phone, reason=row.reason, source=row.source, created_at=row.created_at)


@router.delete("/opt-outs/{opt_out_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_opt_out(
    opt_out_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    ctx: Annotated[BrandContext, Depends(brand_access(Permission.SETTINGS_MANAGE))],
) -> Response:
    repo = TenantRepository(session, OptOut, ctx.brand_id)
    row = await repo.get_or_404(opt_out_id)
    await repo.delete(row)
    audit.record(
        session,
        "optout.removed",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="opt_out",
        resource_id=opt_out_id,
        ip=client_ip(request),
        details={"phone": mask_phone(row.phone)},
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
