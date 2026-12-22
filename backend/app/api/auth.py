"""Login, token refresh (rotating, httpOnly cookie), logout, current user."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select, update

from app.api.deps import CurrentUser, SessionDep, SettingsDep, client_ip
from app.core.config import Settings
from app.core.errors import RateLimited, Unauthorized
from app.core.rbac import Role, permissions_for
from app.core.security import (
    create_access_token,
    hash_password,
    new_refresh_token,
    password_needs_rehash,
    sha256_hex,
    verify_password,
)
from app.db.session import set_tenant
from app.models import Brand, Membership, RefreshToken, User
from app.schemas.auth import ChangePasswordRequest, LoginRequest, MembershipOut, MeResponse, TokenResponse
from app.services import audit
from app.services.passwords import check_password_policy

router = APIRouter(prefix="/auth", tags=["auth"])


def as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive datetimes


def _set_refresh_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.refresh_cookie_name,
        token,
        max_age=settings.refresh_token_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/auth",
    )


def _issue(
    session: SessionDep, settings: Settings, user: User, family: uuid.UUID | None = None
) -> tuple[str, str, int]:
    now = datetime.now(UTC)
    raw = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=sha256_hex(raw),
            family_id=family or uuid.uuid4(),
            created_at=now,
            expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    access, ttl = create_access_token(settings, user.id)
    return access, raw, ttl


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> TokenResponse:
    email = body.email.lower()
    ip = client_ip(request)
    limiter = request.app.state.rate_limiter
    if not await limiter.hit(
        f"login:{ip}:{email}", settings.login_rate_limit, settings.login_rate_window_seconds
    ):
        raise RateLimited(
            "Too many login attempts. Try again later.",
            headers={"Retry-After": str(settings.login_rate_window_seconds)},
        )

    await set_tenant(session, None, bypass=True)  # platform-level audit rows
    user = await session.scalar(select(User).where(User.email == email))
    if (
        not verify_password(body.password, user.password_hash if user else None)
        or user is None
        or not user.is_active
    ):
        audit.record(session, "auth.login_failed", ip=ip, details={"email": email})
        await session.commit()
        raise Unauthorized("Invalid email or password")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = datetime.now(UTC)
    access, refresh, ttl = _issue(session, settings, user)
    audit.record(session, "auth.login", actor_user_id=user.id, ip=ip)
    await session.commit()
    _set_refresh_cookie(response, settings, refresh)
    return TokenResponse(access_token=access, expires_in=ttl)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> TokenResponse:
    raw = request.cookies.get(settings.refresh_cookie_name)
    if not raw:
        raise Unauthorized("No refresh token")
    await set_tenant(session, None, bypass=True)
    token = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw)))
    now = datetime.now(UTC)
    if token is None:
        raise Unauthorized("Invalid refresh token")
    if token.revoked_at is not None:
        # A rotated token was used again: likely stolen. Revoke the whole family.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        audit.record(
            session, "auth.refresh_reuse_detected", actor_user_id=token.user_id, ip=client_ip(request)
        )
        await session.commit()
        response.delete_cookie(settings.refresh_cookie_name, path="/auth")
        raise Unauthorized("Refresh token reuse detected; please log in again")
    user = await session.get(User, token.user_id)
    if as_utc(token.expires_at) <= now or user is None or not user.is_active:
        raise Unauthorized("Refresh token expired")
    token.revoked_at = now
    access, new_raw, ttl = _issue(session, settings, user, family=token.family_id)
    await session.commit()
    _set_refresh_cookie(response, settings, new_raw)
    return TokenResponse(access_token=access, expires_in=ttl)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, session: SessionDep, settings: SettingsDep) -> Response:
    raw = request.cookies.get(settings.refresh_cookie_name)
    if raw:
        token = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw)))
        if token and token.revoked_at is None:
            token.revoked_at = datetime.now(UTC)
            await session.commit()
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(settings.refresh_cookie_name, path="/auth")
    return resp


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser, session: SessionDep) -> MeResponse:
    if user.is_super_admin:
        brands = (await session.execute(select(Brand).order_by(Brand.name))).scalars().all()
        roles: dict[uuid.UUID, str | None] = {m.brand_id: m.role for m in user.memberships}
        items = [(b, roles.get(b.id)) for b in brands]
    else:
        rows = await session.execute(
            select(Brand, Membership.role)
            .join(Membership, Membership.brand_id == Brand.id)
            .where(Membership.user_id == user.id)
            .order_by(Brand.name)
        )
        items = [(b, r) for b, r in rows.all()]
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_super_admin=user.is_super_admin,
        brands=[
            MembershipOut(
                brand_id=b.id,
                brand_name=b.name,
                brand_slug=b.slug,
                role=r,
                permissions=sorted(
                    p.value
                    for p in permissions_for(Role(r) if r else None, is_super_admin=user.is_super_admin)
                ),
            )
            for b, r in items
        ],
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> Response:
    if not verify_password(body.current_password, user.password_hash):
        raise Unauthorized("Current password is incorrect")
    check_password_policy(settings, body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    # Sign out every other session.
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await set_tenant(session, None, bypass=True)
    audit.record(session, "auth.password_changed", actor_user_id=user.id, ip=client_ip(request))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
