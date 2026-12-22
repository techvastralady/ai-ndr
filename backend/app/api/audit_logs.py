from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.deps import BrandContext, SessionDep, SuperAdmin, brand_access
from app.core.rbac import Permission
from app.db.session import set_tenant
from app.models import AuditLog
from app.schemas.audit import AuditLogOut
from app.tenancy.repository import TenantRepository

router = APIRouter(tags=["audit"])


@router.get("/brands/{brand_id}/audit-logs", response_model=list[AuditLogOut])
async def brand_audit_logs(
    ctx: Annotated[BrandContext, Depends(brand_access(Permission.AUDIT_VIEW))],
    session: SessionDep,
    action: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLog]:
    repo = TenantRepository(session, AuditLog, ctx.brand_id)
    where = [AuditLog.action == action] if action else []
    return list(await repo.list(*where, order_by=AuditLog.created_at.desc(), limit=limit, offset=offset))


@router.get("/admin/audit-logs", response_model=list[AuditLogOut])
async def platform_audit_logs(
    user: SuperAdmin,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLog]:
    await set_tenant(session, None, bypass=True)  # super admin sees all brands + platform events
    q = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    return list((await session.execute(q)).scalars().all())
