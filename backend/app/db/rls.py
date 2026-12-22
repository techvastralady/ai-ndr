"""PostgreSQL row-level security policy SQL, used by migrations.

A row is visible/writable only when its brand_id equals the transaction's `app.brand_id`
setting, or when `app.rls_bypass` = 'on' (explicit system operations such as API-key lookup).
FORCE makes the policy apply to the table owner too. Superusers always bypass RLS, so the
application must connect as a normal (non-superuser) role in pilot/production.
"""

POLICY_NAME = "tenant_isolation"

_CONDITION = (
    "current_setting('app.rls_bypass', true) = 'on' "
    "OR brand_id = NULLIF(current_setting('app.brand_id', true), '')::uuid"
)


def enable_rls_sql(table: str) -> list[str]:
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY {POLICY_NAME} ON {table} USING ({_CONDITION}) WITH CHECK ({_CONDITION})",
    ]


def disable_rls_sql(table: str) -> list[str]:
    return [
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]
