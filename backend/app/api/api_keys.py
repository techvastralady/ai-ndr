import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import BrandContext, SessionDep, brand_access, client_ip
from app.core.rbac import Permission
from app.core.security import new_api_key
from app.models import ApiKey
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyOut
from app.services import audit
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/api-keys", tags=["api keys"])
Manage = Annotated[BrandContext, Depends(brand_access(Permission.API_KEYS_MANAGE))]


@router.get("", response_model=list[ApiKeyOut])
async def list_keys(ctx: Manage, session: SessionDep) -> list[ApiKey]:
    repo = TenantRepository(session, ApiKey, ctx.brand_id)
    return list(await repo.list(order_by=ApiKey.created_at.desc()))


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_key(body: ApiKeyCreate, request: Request, ctx: Manage, session: SessionDep) -> ApiKeyCreated:
    full, lookup, key_hash = new_api_key()
    repo = TenantRepository(session, ApiKey, ctx.brand_id)
    key = repo.add(ApiKey(name=body.name, lookup=lookup, key_hash=key_hash, created_by=ctx.user.id))
    await session.flush()
    audit.record(
        session,
        "api_key.created",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="api_key",
        resource_id=key.id,
        ip=client_ip(request),
        details={"name": body.name},
    )
    await session.commit()
    return ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=full)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(key_id: uuid.UUID, request: Request, ctx: Manage, session: SessionDep) -> Response:
    repo = TenantRepository(session, ApiKey, ctx.brand_id)
    key = await repo.get_or_404(key_id)
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        audit.record(
            session,
            "api_key.revoked",
            brand_id=ctx.brand_id,
            actor_user_id=ctx.user.id,
            resource_type="api_key",
            resource_id=key.id,
            ip=client_ip(request),
        )
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
