"""Import every model so Base.metadata is complete (used by Alembic and tests)."""

from app.models.api_key import ApiKey
from app.models.audit import AuditLog
from app.models.brand import Brand
from app.models.user import Membership, RefreshToken, User

__all__ = ["ApiKey", "AuditLog", "Brand", "Membership", "RefreshToken", "User"]

# Tables protected by PostgreSQL row-level security (must all have a brand_id column).
RLS_TABLES = ("api_keys", "audit_logs")
