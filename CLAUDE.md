# CLAUDE.md — standing rules for every Claude session on this repo

This repo is a self-hostable Indian-language voice AI + multi-brand NDR (Non-Delivery Report) calling platform.
The owner is not an ML/infra engineer: explain important decisions in plain language.

## Approval-required actions (NEVER do these without an explicit "yes" from the owner in chat)
- Buy GPU time, activate any paid cloud service, enable paid APIs, enter payment details.
- Deploy to production, change DNS/domains, make irreversible infra changes.
- Place a real phone call or send a real customer message (SMS/WhatsApp/email).
- Import real customer data, or use customer audio for training.
- Clone or imitate a real, identifiable person's voice.
- Delete important data.
When asking, always state: (1) the action, (2) why, (3) whether it costs money, (4) expected INR amount, (5) what happens if declined.
Log every approval request and decision in `docs/APPROVAL_REQUIRED.md`.

Note: a Unicommerce connector and a Shopify connector are attached to the owner's Claude account. Reading them touches REAL
customer data → do not query them for development; use mocks and synthetic data until the owner approves a specific import.

## Engineering rules
- Mock first: every external dependency (telephony, courier, OMS, Shopify, models) has a mock implementation and tests
  before any live credentials are needed.
- Never claim capacity (e.g. "1,000 calls/day") that has not been measured. Record measurements in `docs/AI_MODEL_EVALUATION.md`
  and load-test results in `docs/PERFORMANCE.md`.
- Never claim a delivery is rescheduled unless the courier/OMS adapter returned a confirmed success.
- Tenant isolation: every tenant-owned table has `brand_id`; every query goes through the tenant-scoped repository layer.
  Add a tenant-isolation test for every new tenant-owned resource.
- No secrets in code or git. Only `.env.example` with placeholders.
- Model registry: never overwrite a model/checkpoint; always new version.
- Record license of every model and dataset before using it. Non-commercial licenses are flagged and kept out of the
  production path.
- Small, independently testable steps. After each phase: run tests, fix, update docs + `CHANGELOG.md`, commit, report.

## Dev environment facts (Phase 0, 2026-12-22)
- Windows 11, Ryzen 7 7735HS (8C/16T), 13 GB RAM, AMD Radeon 680M iGPU (no CUDA), ~32 GB free disk.
- Installed: git, Python 3.12, Node 26, npm, ffmpeg. NOT installed: Docker, WSL2, PostgreSQL, Redis, gh CLI.
- So local dev must run without Docker: backend supports SQLite + in-process queue for dev/tests; Postgres + Redis
  are exercised in GitHub Actions CI (free service containers) and Docker Compose once Docker is available.
- GPU work (fine-tuning, GPU benchmarks) happens in free Colab/Kaggle notebooks under `ai_lab/notebooks/`.

- Windows MAX_PATH: the session folder path is very long, so pip cannot install inside it. The backend venv lives at
  `C:/Users/admin/.venvs/ndr-backend` (outside the repo). Windows Smart App Control blocks mypy's compiled build, so mypy is
  installed with `pip install --no-binary mypy mypy` locally.

- File encoding: when editing files with Python on this PC ALWAYS pass `encoding="utf-8"` to read_text/write_text
  (the Windows default cp1252 corrupts characters like … · ₹ and breaks the Next.js build).
- Before pushing, run `backend/check.sh` (same checks as CI, incl. `ruff check .` over tests and alembic check).
- Blob storage uses Windows extended-length paths (`app/lab/storage.fs_path`); keep new file paths short anyway.
- Scripted edits: always `assert old in s` before `s.replace(old, new)` (ruff format reflows code, and a silent
  no-op replace already caused one bug). Prefer the Edit tool for small changes.
- Paths: the repo lives in a deep folder; keep new file names short (Windows 260-char path limit).

## Commands
Backend (from `backend/`, `PY=C:/Users/admin/.venvs/ndr-backend/Scripts/python.exe`):
- Install: `$PY -m pip install -e ".[dev]"` (then reinstall mypy with `--no-binary mypy` on this PC)
- Tests: `$PY -m pytest -q` · Lint: `$PY -m ruff check . && $PY -m ruff format --check .` · Types: `$PY -m mypy app`
- Run: `$PY -m uvicorn app.main:app --reload --port 8000` · Migrations: `$PY -m app.cli migrate`
- Worker (scheduler + webhooks): `$PY -m app.worker` (`--once` for one pass)
- Admin: `$PY -m app.cli create-superadmin --email you@x.com` · Demo data (free_dev): `$PY -m app.cli seed-demo`
- New tenant-owned table: add `brand_id`, list it in `RLS_TABLES` (app/models/__init__.py) AND enable RLS in its
  migration via `app.db.rls.enable_rls_sql`; access it only through `TenantRepository`.
Frontend (from `frontend/`): `npm run dev` · `npm run lint` · `npm run typecheck` · `npm run build`
Next.js is v16: read `frontend/AGENTS.md` and `node_modules/next/dist/docs/` before writing Next code.
Full stack with Docker: `docker compose up --build` (from repo root).
CI: `.github/workflows/ci.yml` runs all of the above plus Postgres/Redis tests, Docker builds and gitleaks.
