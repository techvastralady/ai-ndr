# Changelog

## [0.2.0] — 2026-12-22 — Phase 2
- Auth: argon2id, JWT access tokens (memory only in browser), rotating httpOnly refresh cookie with reuse detection,
  logout, password change (signs out other sessions), login rate limiting.
- RBAC: super admin + brand_admin / ops_manager / calling_agent / analyst with a permission matrix.
- Tenant isolation: TenantRepository, PostgreSQL row-level security, 404 for other brands' resources.
- Endpoints: brands, overview metrics (no invented numbers), team, API keys, audit logs, integration whoami.
- Admin CLI: migrate, create-superadmin, seed-demo.
- Dashboard: login, 23-page navigation filtered by permission, brand switcher, six working pages.
- Tests: 54 backend tests (+5 Postgres-only RLS tests in CI).

## [0.1.0] — 2026-12-22 — Phase 1
- Backend: FastAPI app factory, pydantic settings with safety rails (live calls impossible in free_dev; real secret
  required outside free_dev), structlog, async SQLAlchemy + Alembic, health endpoints, CORS; 7 tests.
- Frontend: Next.js 16 / TypeScript / Tailwind 4 shell with live system-health panel.
- Docker: backend + frontend images, compose stack with Postgres 17 and Redis 7.
- CI: GitHub Actions for lint, mypy, tests on SQLite and Postgres/Redis, frontend build, Docker build, gitleaks.

## [0.0.1] — 2026-12-22 — Phase 0
- Environment inspection, architecture, project plan, compliance checklist, approval log.
- Repository skeleton, `.env.example`, `.gitignore`, `CLAUDE.md` standing rules.
