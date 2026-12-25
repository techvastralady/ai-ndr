import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select

from app.api.deps import BrandContext, SessionDep, SettingsDep, brand_access, client_ip
from app.core.errors import AppError, Conflict, Forbidden
from app.core.rbac import Permission, Role
from app.core.security import hash_password
from app.models import Membership, User
from app.schemas.team import MemberCreate, MemberOut, MemberUpdate
from app.services import audit
from app.services.passwords import check_password_policy
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/members", tags=["team"])
View = Annotated[BrandContext, Depends(brand_access(Permission.TEAM_VIEW))]
Manage = Annotated[BrandContext, Depends(brand_access(Permission.TEAM_MANAGE))]


def _out(m: Membership, u: User) -> MemberOut:
    return MemberOut(
        membership_id=m.id,
        user_id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=m.role,
        is_active=u.is_active,
        created_at=m.created_at,
    )


async def _admin_count(repo: TenantRepository[Membership]) -> int:
    return await repo.count(Membership.role == Role.BRAND_ADMIN.value)


@router.get("", response_model=list[MemberOut])
async def list_members(ctx: View, session: SessionDep) -> list[MemberOut]:
    repo = TenantRepository(session, Membership, ctx.brand_id)
    rows = await session.execute(
        repo.query().add_columns(User).join(User, User.id == Membership.user_id).order_by(User.email)
    )
    pairs: list[tuple[Membership, User]] = [(r[0], r[1]) for r in rows.all()]
    return [_out(m, u) for m, u in pairs]


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    body: MemberCreate, request: Request, ctx: Manage, session: SessionDep, settings: SettingsDep
) -> MemberOut:
    repo = TenantRepository(session, Membership, ctx.brand_id)
    email = body.email.lower()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        if not body.initial_password:
            raise AppError("initial_password is required for a new user")
        check_password_policy(settings, body.initial_password, email)
        user = User(email=email, full_name=body.full_name, password_hash=hash_password(body.initial_password))
        session.add(user)
        await session.flush()
    elif await repo.list(Membership.user_id == user.id):
        raise Conflict("User is already a member of this brand")
    m = repo.add(Membership(user_id=user.id, role=body.role.value))
    await session.flush()
    audit.record(
        session,
        "team.member_added",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="membership",
        resource_id=m.id,
        ip=client_ip(request),
        details={"email": email, "role": body.role.value},
    )
    await session.commit()
    return _out(m, user)


@router.patch("/{membership_id}", response_model=MemberOut)
async def change_role(
    membership_id: uuid.UUID, body: MemberUpdate, request: Request, ctx: Manage, session: SessionDep
) -> MemberOut:
    repo = TenantRepository(session, Membership, ctx.brand_id)
    m = await repo.get_or_404(membership_id)
    if m.role == Role.BRAND_ADMIN and body.role != Role.BRAND_ADMIN and await _admin_count(repo) <= 1:
        raise Forbidden("A brand must keep at least one brand admin")
    old, m.role = m.role, body.role.value
    audit.record(
        session,
        "team.role_changed",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="membership",
        resource_id=m.id,
        ip=client_ip(request),
        details={"from": old, "to": m.role},
    )
    await session.commit()
    user = await session.get(User, m.user_id)
    assert user is not None
    return _out(m, user)


@router.delete("/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(membership_id: uuid.UUID, request: Request, ctx: Manage, session: SessionDep) -> Response:
    repo = TenantRepository(session, Membership, ctx.brand_id)
    m = await repo.get_or_404(membership_id)
    if m.role == Role.BRAND_ADMIN and await _admin_count(repo) <= 1:
        raise Forbidden("A brand must keep at least one brand admin")
    await repo.delete(m)
    audit.record(
        session,
        "team.member_removed",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="membership",
        resource_id=membership_id,
        ip=client_ip(request),
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
