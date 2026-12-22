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

## Profiles B (pilot) and C (production) — one Linux server (Phase 10)
Nothing below is done until the owner approves a server and its cost (APPROVAL_REQUIRED.md #6). Files: `deploy/`.

### What runs
| Service | Role | Exposed |
|---|---|---|
| caddy | HTTPS (free automatic Let's Encrypt certificates), security headers, WebSockets | 80, 443 |
| frontend | dashboard (`APP_DOMAIN`) | via Caddy |
| backend | API (`API_DOMAIN`), Plivo webhooks + audio WebSocket, scheduler when `WORKER_IN_API=true` | via Caddy |
| worker | scheduler for mock/simulated calls (profile `separate-worker`; not with Plivo) | no |
| postgres 17 | database; the app connects as the restricted `ndr_app` role so row-level security applies | no |
| redis 7 | rate limits | no |
| prometheus | metrics + alert rules (profile `monitoring`) | no |

### Steps
1. Create an Ubuntu 24.04 server (4 vCPU / 8 GB is enough for the platform; speech models need more, see
   CLOUD_COST_ESTIMATE.md). Paste `deploy/cloud-init.yml` as user data after replacing `OWNER_SSH_PUBLIC_KEY`. It
   installs Docker, a firewall (22/80/443 only), fail2ban and automatic security updates.
2. Point two DNS records at the server: `APP_DOMAIN` (dashboard) and `API_DOMAIN` (API). (DNS change = approval.)
3. On the server: `git clone` the repo to `/opt/ndr`, `cp deploy/.env.production.example deploy/.env.production`,
   fill in every value (secrets: `openssl rand -base64 48`; Fernet key via the command in the file). Never commit it.
4. Start: `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production up -d --build`.
   The backend runs migrations as the owner role, then serves as `ndr_app`.
5. Create the first admin:
   `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production exec -e NDR_ADMIN_PASSWORD='<strong>' backend python -m app.cli create-superadmin --email you@yourcompany.com`
6. Check `https://API_DOMAIN/health/ready` and log in at `https://APP_DOMAIN`.
7. Backups: `crontab -e` → `30 2 * * * cd /opt/ndr && deploy/backup.sh >> /var/log/ndr-backup.log 2>&1`.
   Set `BACKUP_PASSPHRASE` so backups are encrypted, and copy them off the server (another provider/region).
   Test a restore at least monthly: `deploy/restore.sh <file>` (asks for confirmation; replaces the data).
8. Monitoring (optional, free): write `METRICS_TOKEN` into `deploy/monitoring/metrics_token`, then add
   `--profile monitoring`. Prometheus evaluates `deploy/monitoring/alerts.yml` (API down, error rate, slow API,
   scheduler stale, call backlog, failing webhooks). Sending alerts by email/WhatsApp needs an Alertmanager receiver:
   choose a channel first. An external uptime check of `/health/ready` is recommended.
9. Live calls (separately approved): set `TELEPHONY_PROVIDER=plivo`, `TELEPHONY_LIVE_CALLS_ENABLED=true`,
   `WORKER_IN_API=true`, Plivo values and `TELEPHONY_ALLOWED_NUMBERS`; see TELEPHONY_PROVIDERS.md.

### Updating
`git pull && docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production up -d --build`
(take a backup first; migrations run automatically and never drop data).

### Verified so far
`.github/workflows/deploy-check.yml` runs on GitHub: builds the backend, starts Postgres/Redis/API from the production
compose file, checks the app connects as the non-superuser role, then backs up, deletes data and restores it.
Not verified: Caddy/HTTPS (needs a real domain), the frontend container behind Caddy, a real server.
