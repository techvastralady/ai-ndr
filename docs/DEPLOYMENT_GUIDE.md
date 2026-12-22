# Deployment guide

## Profile A — free development (₹0)

### Option 1: without Docker (works on this PC today)
1. Backend, in PowerShell from `backend/`:
   ```
   py -3.12 -m venv C:\Users\<you>\.venvs\ndr-backend
   C:\Users\<you>\.venvs\ndr-backend\Scripts\python.exe -m pip install -e ".[dev]"
   C:\Users\<you>\.venvs\ndr-backend\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
   ```
   The venv is kept at a short path because Windows' 260-character path limit breaks pip in deep folders.
   Data goes to `backend/storage/dev.db` (SQLite). No Postgres/Redis needed.
   First time: `...python.exe -m app.cli migrate`, then either `-m app.cli create-superadmin --email you@example.com`
   or, for synthetic demo brands/users, set `NDR_DEMO_PASSWORD` and run `-m app.cli seed-demo`.
2. Frontend, from `frontend/`: `npm install` then `npm run dev` → open http://localhost:3000.
   The System health card should show status ok, profile free_dev, telephony mock, live calls off.

### Option 2: with Docker Desktop
From the repo root: `docker compose up --build` → dashboard http://localhost:3000, API http://localhost:8000/docs.
Uses Postgres 17 + Redis 7 containers with dev-only passwords.

## Profiles B (pilot) and C (production)
Documented in Phase 10 and activated only after owner approval (see APPROVAL_REQUIRED.md).
