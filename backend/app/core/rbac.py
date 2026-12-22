"""Roles and permissions. Super admin is a user flag, not a brand role."""

from enum import StrEnum


class Role(StrEnum):
    BRAND_ADMIN = "brand_admin"
    OPS_MANAGER = "ops_manager"
    CALLING_AGENT = "calling_agent"
    ANALYST = "analyst"


class Permission(StrEnum):
    BRAND_VIEW = "brand:view"
    BRAND_MANAGE = "brand:manage"
    TEAM_VIEW = "team:view"
    TEAM_MANAGE = "team:manage"
    API_KEYS_MANAGE = "api_keys:manage"
    AUDIT_VIEW = "audit:view"
    ORDERS_VIEW = "orders:view"
    ORDERS_MANAGE = "orders:manage"
    CALLS_VIEW = "calls:view"
    CALLS_MANAGE = "calls:manage"
    CAMPAIGNS_MANAGE = "campaigns:manage"
    REPORTS_VIEW = "reports:view"
    AI_LAB_MANAGE = "ai_lab:manage"
    SETTINGS_MANAGE = "settings:manage"


P = Permission
ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.BRAND_ADMIN: frozenset(Permission),
    Role.OPS_MANAGER: frozenset(
        {
            P.BRAND_VIEW,
            P.TEAM_VIEW,
            P.ORDERS_VIEW,
            P.ORDERS_MANAGE,
            P.CALLS_VIEW,
            P.CALLS_MANAGE,
            P.CAMPAIGNS_MANAGE,
            P.REPORTS_VIEW,
        }
    ),
    Role.CALLING_AGENT: frozenset({P.BRAND_VIEW, P.ORDERS_VIEW, P.CALLS_VIEW, P.CALLS_MANAGE}),
    Role.ANALYST: frozenset({P.BRAND_VIEW, P.ORDERS_VIEW, P.CALLS_VIEW, P.REPORTS_VIEW}),
}


def permissions_for(role: Role | None, *, is_super_admin: bool) -> frozenset[Permission]:
    if is_super_admin:
        return frozenset(Permission)
    return ROLE_PERMISSIONS.get(role, frozenset()) if role else frozenset()
