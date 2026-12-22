# Changelog

## [0.4.0] — 2026-12-22 — Phase 4
- AI Training Lab: datasets (ASR/TTS/NLU) with source type + licence; audio upload (single, bulk + CSV manifest),
  validation via ffprobe/ffmpeg (corruption, length, silence, clipping, sample rate), transcript normalisation and
  code-switch detection for hi/gu/en.
- Duplicate detection: exact bytes, same decoded audio, and a gain-robust fingerprint for re-encoded copies.
- Consent records (recording / training / voice_cloning / commercial_use) and version gates; customer-call audio is
  blocked without owner approval; unknown licences rejected.
- Immutable, SHA-256-verified dataset versions (JSONL manifests in content-addressed storage).
- Model catalogue (21 researched models) and per-brand model registry: auto version numbers, no checkpoint
  overwrite, commercial-use propagation, production gate, previous production retired.
- Synthetic NDR intent dataset: 234 labelled replies (Hindi, Gujarati, English, code-switched, 18 hard cases).
- Fixes: duplicate check matched new uploads against themselves; Hindi/Gujarati filenames were mangled; storage
  failed in deep Windows folders (extended-length paths); unhandled errors reached the browser without CORS headers
  (now JSON 500 with request id). CI: ffmpeg, `alembic check`; local `backend/check.sh` mirrors CI. 168 tests.

## [0.3.0] — 2026-12-22 — Phase 3
- Common order/NDR schema; 13 new tenant tables, all with PostgreSQL RLS (coverage test in CI).
- Integrations (mock-first): synthetic source, CSV import (row-level errors), generic REST, courier webhook with
  reason-code map, Shopify (HMAC verify + order mapping), Unicommerce (shipping-package mapping). Live mode blocked.
- Credentials encrypted at rest (Fernet); inbound/outbound webhooks HMAC-signed with 5-min replay window; outbound
  retries with backoff; non-localhost delivery held in mock mode.
- Scheduler: DB-backed queue, calling windows (hard 09:00–21:00, brand timezone), retries moved into next window,
  concurrency and daily caps, opt-out list, mock telephony provider, `python -m app.worker`.
- Delivery actions only "confirmed" when an adapter confirms; refusals are not counted as recovery.
- Overview metrics computed from records; intent accuracy and costs stay empty until measurable.
- Fixed: SQLite returned timezone-less datetimes (UTC shown as local time) → UTCDateTime type.
- Dashboard: Orders, NDR Queue (CSV import, detail, actions), Call Campaigns, Webhook Settings (integrations,
  outbound endpoints, deliveries, do-not-call list). 128 backend tests.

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
