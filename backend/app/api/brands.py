from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import BrandContext, CurrentUser, SessionDep, SuperAdmin, brand_access, client_ip
from app.core.errors import Conflict, Forbidden
from app.core.rbac import Permission
from app.db.session import set_tenant
from app.models import Brand, Membership
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate, OverviewMetrics
from app.services import audit

router = APIRouter(prefix="/brands", tags=["brands"])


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
    ctx: Annotated[BrandContext, Depends(brand_access(Permission.BRAND_VIEW))],
) -> OverviewMetrics:
    # Real numbers arrive with the NDR engine (Phase 3+). Never show invented figures.
    return OverviewMetrics(data_available=False)
