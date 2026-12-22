# Changelog

## [0.1.0] — 2026-12-22 — Phase 1
- Backend: FastAPI app factory, pydantic settings with safety rails (live calls impossible in free_dev; real secret
  required outside free_dev), structlog, async SQLAlchemy + Alembic, health endpoints, CORS; 7 tests.
- Frontend: Next.js 16 / TypeScript / Tailwind 4 shell with live system-health panel.
- Docker: backend + frontend images, compose stack with Postgres 17 and Redis 7.
- CI: GitHub Actions for lint, mypy, tests on SQLite and Postgres/Redis, frontend build, Docker build, gitleaks.

## [0.0.1] — 2026-12-22 — Phase 0
- Environment inspection, architecture, project plan, compliance checklist, approval log.
- Repository skeleton, `.env.example`, `.gitignore`, `CLAUDE.md` standing rules.
