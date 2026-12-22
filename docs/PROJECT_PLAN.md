# Project plan

Language scope (owner decision 2026-12-22): **Hindi, English and Hinglish**. Gujarati is out of scope. (Applied from Phase 5 onward; earlier phase notes below
are kept as written.)

Legend: ✅ done · 🔄 in progress · ⏳ pending · ⛔ blocked (needs owner action/approval)

## Phase 0 — Environment & plan (✅ approved 2026-12-22)
- ✅ Inspect local machine, tools, GitHub access
- ✅ Research model licences / telephony / free GPU (see AI_MODEL_EVALUATION.md)
- ✅ Repo skeleton, CLAUDE.md rules, docs set, approval log
- ✅ Owner approved plan → Phase 1

## Phase 1 — Foundations (₹0) — ✅ done (CI green on GitHub 2026-12-22)
1. ✅ Python project (`backend/pyproject.toml`, ruff, pytest, mypy strict), settings with safety rails, structured
   logging, async SQLAlchemy, Alembic, `/health/live` + `/health/ready`, CORS.
2. ✅ Next.js 16 + TypeScript + Tailwind 4 shell showing live backend health.
3. ✅ Dockerfiles (non-root) + `docker-compose.yml` (Postgres, Redis, backend, frontend).
4. ✅ GitHub Actions CI: lint/types/tests on SQLite, migrations + tests on Postgres/Redis, frontend build, Docker
   build, gitleaks secret scan (findings reported as redacted annotations). ✅ All jobs green.
5. ✅ Docs: CLAUDE.md commands, DEPLOYMENT_GUIDE profile A, API doc skeleton.
**Done when:** `pytest` passes locally ✅ and in CI ✅; compose validated and images built in CI ✅. Worker queue deferred to Phase 3 where
it is first needed.

## Phase 2 — Backend core, auth, frontend shell (₹0) — ✅ done 2026-12-22
1. ✅ Settings with safety rails, request IDs, uniform error body, structured access logs.
2. ✅ Models: Brand, User, Membership(role), RefreshToken, ApiKey, AuditLog; migration 0001.
3. ✅ Auth: login, rotating refresh cookie (reuse detection), logout, change password, argon2id, JWT,
   per-brand API keys (hash only), RBAC permission matrix, login rate limiting (memory/Redis).
   No public self-registration: super admin creates brands; brand admins add members.
4. ✅ TenantRepository + PostgreSQL RLS on api_keys/audit_logs; auto-discovering cross-brand isolation test;
   RLS tests run in CI as a non-superuser role.
5. ✅ Next.js shell: login, sidebar with all 23 pages (17 placeholders show their phase), brand switcher,
   working Overview, Brand Management, Team Management, Audit Logs, Settings (password, API keys), System Health.
6. ✅ Admin CLI: migrate, create-superadmin, seed-demo (synthetic).
**Done when:** isolation tests pass ✅ (local + CI Postgres); log in to the dashboard locally ✅ (checked in browser as
brand admin and analyst).

## Phase 3 — NDR orders, queue, mock integrations (₹0) — ✅ done 2026-12-22
1. Common order schema: Order, Customer, Shipment, NdrEvent, DeliveryAction, ActionResult.
2. Adapters: mock, CSV import, generic REST + signed webhooks; Shopify + Unicommerce adapters against mocks.
3. NDR queue, campaign model, scheduler (calling hours per brand/timezone, retry policy, concurrency caps, opt-out/DND list).
4. Dashboard: Orders, NDR Queue, Call Campaigns, Webhook Settings.
**Done when:** a synthetic CSV of NDRs flows into a scheduled campaign with retries — all mocked. ✅ Verified in tests
and in the browser (25-row synthetic CSV + 10 mock-source NDRs → campaign → simulated calls → retries/actions).
Delivered: common schema; adapters mock / CSV / generic REST / courier / Shopify / Unicommerce (fixture-tested, live
mode blocked); Fernet-encrypted credentials; signed inbound + outbound webhooks; DB-backed scheduler with hard
09:00–21:00 window, retries, concurrency + daily caps, opt-outs; worker (`python -m app.worker`); 4 dashboard pages.
Not yet: live Shopify/Unicommerce API clients (need sandbox + approval); real calls (Phase 7).

## Phase 4 — AI Training Lab & dataset manager (₹0) — ✅ done 2026-12-22
1. Dataset upload, validation (ffprobe/soundfile), duplicate detection, consent/licence records, versioned manifests.
2. Model registry API + UI.
3. Synthetic dataset generator: NDR conversations in Hindi, Gujarati, English, Hinglish, Gujarati-English (text first;
   synthetic audio via open TTS later).
**Done when:** a dataset can be uploaded, validated, versioned, and referenced by a registry entry. ✅ Verified in
tests and in the browser (upload → consent gate → version → registry → promote → retire).
Delivered: audio checks (ffprobe/ffmpeg), exact/re-encode/near-duplicate detection, consent records with scopes,
licence + consent + customer-audio gates, immutable hash-verified versions, 21-model catalogue, per-brand registry
with commercial-use propagation, 234-item synthetic intent set, 6 dashboard pages, TRAINING_GUIDE.md.
Known limits: synthetic text not yet reviewed by native speakers and skewed to RESCHEDULE (105/234); no training or
benchmark has run yet (Phase 5/6).

## Phase 5 — ASR/TTS benchmarking (₹0 using free notebooks; CPU locally) — 🔄 harness ✅ · Whisper small CPU run ✅ (Hindi not usable) · GPU/Indic runs ⛔ awaiting approval
1. Benchmark harness: WER/CER per language, code-switch subset, noise-augmented subset (8 kHz telephone simulation),
   latency + RAM/VRAM.
2. Run candidates on CPU locally (small models) and GPU in Colab/Kaggle notebooks.
3. Record results in AI_MODEL_EVALUATION.md; pick default ASR + TTS per language.
**Honest note:** free GPU availability is not guaranteed; quotas change. If unavailable, CPU-only results come first.
Status 2026-12-22: ✅ metrics, conditions, engine adapters, runner + CLI, report import/registry link, dashboard
comparison tables, Colab/Kaggle notebooks, FLEURS prep script (no remote code), 15 tests.
Scope update 2026-12-22: benchmarks run on Hindi + English (FLEURS hi/en) and Hinglish; synthetic intent
set is now `nlu_ndr_v2.jsonl` (149 items, no Gujarati).
⛔ Next: (a) owner approves downloads (#4), (b) CPU run of Whisper small on this PC, (c) owner runs the GPU
notebooks (needs Google/Kaggle + Hugging Face sign-in and accepting AI4Bharat terms), (d) import, pick defaults.

## Phase 6 — Conversation engine & intent classification (₹0) — ✅ rules engine done · LLM layer later
Status (2026-12-22): kit-driven NLU + dialog engine + tools + outcomes in DB + evaluation + sandbox simulator.
Text-only quality on unseen wording ≈ 3 in 4 calls (blind first runs 31/40, 22/30). The small-LLM layer (item 2)
is deferred: it needs a model download (approval) and is only worth it once real transcripts show where rules fail.
1. Rule/lexicon NLU + date parser; Hindi/English/Hinglish test sets (≥300 labelled utterances to start), built on
   the owner's agent kit (`ai_lab/agent_kit`: reasons N00–N16, 15 outcomes, rules R06–R24, 55 test cases).
2. Small LLM JSON-mode NLU (quantized, CPU via llama.cpp first); ensemble + confidence.
3. Dialog state machine for the NDR script; confirmation flow; action audit log.
4. Optional: LoRA fine-tune notebook for the small LLM on synthetic data.
**Done when:** intent accuracy measured per language on held-out set and recorded. (Outcome accuracy recorded in
AI_MODEL_EVALUATION.md; per-language split: Hinglish/Hindi 35+26 cases, English 5+4 — English needs more cases.)

## Phase 7 — Voice pipeline + mock telephony (₹0) — ✅ done (simulated; no real phone line)
Status (2026-12-22): own frame-based voice pipeline (`backend/app/voice`): VAD, barge-in, silence/duration guards,
honest dead-air accounting; simulated customers + `simulated` telephony provider run through the scheduler; outcome +
audit trail end to end (test). Real audio on this PC (Windows English voices + Whisper small): 5/5 calls correct,
customer waits ~2.9–3.7 s after speaking (too slow; see PERFORMANCE.md). Call History, Customer Responses, simulator
microphone + spoken replies. Pipecat deferred to the live-telephony step (see ARCHITECTURE 2.5). Hindi audio is not
tested with real speech: no Hindi voice on this PC and Whisper small is poor at Hindi.
1. Pipecat pipeline with our ASR/TTS/NLU services; VAD, barge-in, silence and duration guards.
2. MockTelephonyProvider streaming synthetic customer audio; full call end-to-end locally.
3. Text-mode "call simulator" in the dashboard to talk to the bot by typing or browser microphone.
**Done when:** a simulated call produces a correct CallOutcome and audit trail end-to-end.

## Phase 8 — Multi-brand management & analytics (₹0) — ✅ done
Status (2026-12-22): per-brand call script values (the owner's kit settings, validated, versioned, audited), voice
choice (only mock / Windows dev voices are installed; open Hindi TTS needs approval), enabled languages, default
calling window for new campaigns, courier hold days and attempts used by the agent. Usage analytics (attempts,
answer rate, billed minutes per day) and cost analytics (actual ₹0 while everything is simulated; estimates only
from rates the brand enters). Team management, audit log UI and system health were built in Phase 2.
Brand scripts/voices/languages/schedules, team management, usage + cost analytics, audit log UI, system health.

## Phase 9 — End-to-end & performance tests (₹0 locally; GPU numbers need notebook or approved pilot) — 🔄 CPU part ✅
Status (2026-12-22): simulated 1,000-NDR day (1,670 attempts, 0 errors, 58 ms CPU/attempt) and Whisper concurrency
on this CPU (1 call: 1.8 s; 2: 2.9 s; 4: 5.2 s) measured; capacity estimate in PERFORMANCE.md. GPU numbers, Hindi
ASR and PostgreSQL under load still to measure (GPU/notebook downloads need approval).
Load tests with N concurrent synthetic calls; measure ASR/TTS/E2E latency, CPU/RAM/GPU, error rate, backlog.
Publish measured capacity per hardware profile — no unmeasured claims.

## Phase 10 — Production deployment & cost plan (⛔ needs approvals) — ✅ prepared, nothing deployed
Status (2026-12-23): `deploy/` (production compose, Caddy HTTPS, restricted DB role, server setup script, encrypted
backups + restore, Prometheus + alert rules), scheduler inside the API for live calls, `/metrics`, a CI workflow
that tests backup/restore on the production compose file, updated deployment guide, cost plan (measured + published
prices) and compliance review. Blocking before real customers: lawyer sign-off, 160-series number + DLT, retention
purge and customer data export/erase (not built), processor agreement, incident runbook. Approvals open: #4, #5, #6.
Deployment guide, IaC, backup/restore, monitoring. Telephony provider selection + compliance review.
Nothing paid is activated without explicit approval logged in APPROVAL_REQUIRED.md.

## Blocked / owner actions
| Item | Needed for | Status |
|---|---|---|
| GitHub repo | CI, backups of code | ✅ techvastralady/ai-ndr (public — owner to decide on private) |
| Docker Desktop + WSL2 install (free, system change) | local Postgres/Redis/compose | ⏳ optional; CI covers it meanwhile |
| Telephony provider account + KYC | live pilot calls | ⛔ Phase 10, needs approval |
| Real brand/customer data import | pilot | ⛔ needs approval |
| Licensed voice recordings / voice talent consent | custom TTS voice | ⛔ needs approval |
