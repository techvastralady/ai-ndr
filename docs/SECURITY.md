# Security

Planned controls (implemented from Phase 2; each item gets a test):
- Secrets only in environment / secret manager; `.env.example` placeholders only; CI secret scanning (gitleaks).
- Passwords: argon2id. Auth: short-lived JWT access + rotating refresh tokens; per-brand API keys (hashed, prefix-identified).
- RBAC: super_admin, brand_admin, ops_manager, calling_agent, analyst — enforced by a route dependency, tested per endpoint.
- Tenant isolation: tenant-scoped repository + PostgreSQL Row-Level Security + cross-tenant test suite.
- Brand integration credentials encrypted at rest (Fernet), never returned by the API after save.
- Webhooks: HMAC-SHA256 signature + timestamp (replay window 5 min) both inbound and outbound.
- Input validation via Pydantic; upload type/size limits; audio decoded in a sandboxed worker.
- Rate limiting per IP / API key / brand.
- Audit log (append-only) of logins, data access, exports, config changes, model promotions, call actions.
- Data retention jobs per brand; backup + restore procedure tested before pilot.
- Dependency scanning (pip-audit, npm audit) in CI.
