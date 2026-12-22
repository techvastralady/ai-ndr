"""Request dependencies: DB session, authenticated user, brand access, API-key auth."""

import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Forbidden, NotFound, Unauthorized
from app.core.rbac import Permission, Role, permissions_for
from app.core.security import constant_time_equals, decode_access_token, parse_api_key, sha256_hex
from app.db.session import set_tenant
from app.models import ApiKey, Brand, Membership, User

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


async def get_current_user(
    session: SessionDep,
    settings: SettingsDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthorized("Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    user_id = decode_access_token(settings, creds.credentials)
    user = await session.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise Unauthorized("Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_super_admin(user: CurrentUser) -> User:
    if not user.is_super_admin:
        raise Forbidden("Super admin only")
    return user


SuperAdmin = Annotated[User, Depends(require_super_admin)]


@dataclass
class BrandContext:
    brand: Brand
    user: User
    role: Role | None
    permissions: frozenset[Permission] = field(default_factory=frozenset)

    @property
    def brand_id(self) -> uuid.UUID:
        return self.brand.id

    def has(self, perm: Permission) -> bool:
        return perm in self.permissions


def brand_access(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, BrandContext]]:
    """Dependency factory: caller must belong to the brand in the path AND hold `permission`.

    A brand the caller does not belong to returns 404, so other brands' existence is not revealed.
    """

    async def dep(brand_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> BrandContext:
        brand = await session.get(Brand, brand_id)
        role: Role | None = None
        if brand is not None and not user.is_super_admin:
            m = await session.scalar(
                select(Membership).where(Membership.user_id == user.id, Membership.brand_id == brand_id)
            )
            role = Role(m.role) if m else None
        if brand is None or (role is None and not user.is_super_admin):
            raise NotFound("Brand not found")
        perms = permissions_for(role, is_super_admin=user.is_super_admin)
        if permission not in perms:
            raise Forbidden(f"Missing permission {permission.value}")
        await set_tenant(session, brand.id)
        return BrandContext(brand=brand, user=user, role=role, permissions=perms)

    return dep


@dataclass
class ApiKeyContext:
    brand: Brand
    api_key: ApiKey


async def api_key_auth(
    session: SessionDep,
    x_api_key: Annotated[str | None, Header()] = None,
) -> ApiKeyContext:
    lookup = parse_api_key(x_api_key or "")
    if lookup is None:
        raise Unauthorized("Missing or malformed X-API-Key")
    # System lookup: brand is unknown until the key is found, so bypass RLS for this one query.
    await set_tenant(session, None, bypass=True)
    key = await session.scalar(select(ApiKey).where(ApiKey.lookup == lookup))
    if (
        key is None
        or key.revoked_at is not None
        or not constant_time_equals(key.key_hash, sha256_hex(x_api_key or ""))
    ):
        raise Unauthorized("Invalid API key")
    brand = await session.get(Brand, key.brand_id)
    if brand is None or brand.status != "active":
        raise Unauthorized("Invalid API key")
    await set_tenant(session, brand.id)
    key.last_used_at = datetime.now(UTC)
    await session.commit()
    return ApiKeyContext(brand=brand, api_key=key)
