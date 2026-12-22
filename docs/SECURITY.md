# Security

Status 2026-12-22 (Phase 2): implemented and tested — argon2id, JWT + rotating refresh cookie with reuse detection,
RBAC, tenant repository + PostgreSQL RLS, hashed API keys, login rate limit, audit log, uniform errors, gitleaks in CI.
Phase 3 added: Fernet credential encryption (key required outside free_dev), HMAC webhooks with replay window,
write-only credentials, masked phones for read-only roles, outbound delivery held in mock mode, inbound webhook
returns identical 404s before signature check.
Phase 4 added: training data isolated per brand (RLS + storage prefix), content-addressed storage with path
containment, upload type sniffing (renamed executables rejected), size and storage quotas, sanitised filenames,
consent and licence gates, customer-audio training blocked by default, JSON 500s without internals.
Pending: retention jobs, backups, pip-audit/npm audit in CI, malware scanning of uploads.

Known trade-offs: the browser keeps the access token in memory only (15 min) and the refresh token in an httpOnly,
SameSite=Lax cookie scoped to /auth. In pilot/production COOKIE_SECURE must be true (enforced by settings).
No self-service sign-up exists; there is no password-reset email yet (sending email needs owner approval).

Controls:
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
