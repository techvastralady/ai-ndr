# Architecture

Language scope (owner decision 2026-12-22): **Hindi, English and Hinglish**. Gujarati is out of scope.
Call-flow source of truth: `ai_lab/agent_kit/` (owner-provided prompt, knowledge base, tools, rules, tests).

Status: Phase 0 draft (2026-12-22). Model choices are candidates until benchmarked in Phase 5.

## 1. Big picture (plain language)

The platform has four independent parts that talk through well-defined interfaces:

1. **Control plane** (FastAPI backend + Next.js dashboard): brands, users, orders, NDR queue, campaigns, reports, audit logs.
2. **Call orchestrator** (background workers): decides *who* to call *when*, respecting calling hours, retries,
   concurrency limits and opt-outs. Talks to telephony only through a provider interface.
3. **Voice engine**: the real-time "brain + mouth + ears" of a call: audio in → VAD → ASR → conversation → TTS → audio out.
   It knows nothing about which phone company carried the call.
4. **AI Training Lab**: datasets, fine-tuning jobs (run in Colab/Kaggle/cloud GPU), evaluation, and a model registry.
   The voice engine loads models *by registry version*, never by ad-hoc path.

Swapping a telephony provider, courier, OMS, ASR model or TTS model means writing one adapter, not changing the core.

```
                ┌─────────────────────── Next.js dashboard ───────────────────────┐
                └───────────────────────────────┬─────────────────────────────────┘
                                                │ REST + WebSocket (JWT, brand-scoped)
┌────────────┐  webhooks/CSV/API   ┌────────────▼─────────────┐      ┌──────────────────┐
│ Shopify /  │ ──────────────────► │  FastAPI control plane   │◄────►│ PostgreSQL       │
│ Unicommerce│ ◄── action results  │  (tenant-scoped repos)   │      │ (SQLite in dev)  │
│ Couriers   │                     └────────────┬─────────────┘      └──────────────────┘
└────────────┘                                  │ enqueue                  ┌───────────┐
                                    ┌───────────▼────────────┐◄──────────►│ Redis     │
                                    │ Call orchestrator /    │  queue,     │ (optional │
                                    │ scheduler workers      │  locks,     │ in dev)   │
                                    └───────────┬────────────┘  rate lim.  └───────────┘
                                                │ TelephonyProvider interface
                          ┌─────────────────────▼──────────────────────┐
                          │ Mock │ Exotel │ Plivo │ SIP (later)        │
                          └─────────────────────┬──────────────────────┘
                                                │ bidirectional audio (8 kHz μ-law / 16 kHz PCM)
                          ┌─────────────────────▼──────────────────────┐
                          │ Voice engine session (Pipecat pipeline)    │
                          │ resample → VAD → ASR → NLU/dialog → TTS    │
                          └─────────────────────┬──────────────────────┘
                                                │ structured CallOutcome
                                                ▼
                                    control plane → action adapter → courier/OMS
```

## 2. Components

### 2.1 Backend (`backend/`)
- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic migrations.
- DB: PostgreSQL in CI/Docker/prod; SQLite for zero-install local dev and fast unit tests.
- Queue (decided Phase 3): the **database is the queue** (`call_tasks` with `FOR UPDATE SKIP LOCKED` on PostgreSQL),
  driven by `python -m app.worker`. At ~1,000 attempts/day this is reliable, restart-safe and needs no extra service.
  Redis stays optional (rate limits now; real-time pub/sub later). arq/Celery were not needed.
- Auth: email + password (argon2 hashing), JWT access + refresh tokens, API keys per brand for machine integrations.
- RBAC roles: `super_admin`, `brand_admin`, `ops_manager`, `calling_agent`, `analyst`.
- WebSocket: live call status and campaign progress to the dashboard.
- Structured JSON logging (structlog) with `brand_id`, `call_id`, `request_id` on every line.

### 2.2 Tenant isolation
- Every tenant-owned table carries a non-null `brand_id`.
- All data access goes through `TenantScopedRepository`, which takes the `brand_id` from the authenticated principal and
  adds it to every query. Raw sessions are not exposed to route handlers.
- In PostgreSQL we additionally enable **Row-Level Security** policies keyed on a per-transaction `app.brand_id` setting
  (defence in depth: a bug in app code still cannot leak another brand's rows).
- Storage paths for recordings/datasets are prefixed `brands/{brand_id}/...`.
- Brand integration credentials are encrypted at rest (Fernet / AES), decrypted only inside the adapter call.
- A dedicated test suite tries every endpoint with a token from brand A against brand B's resources and expects 404.

### 2.3 Integration layer (`backend/app/integrations/`)
- Common internal schema: `Order`, `Customer`, `Shipment`, `NdrEvent`, `DeliveryAction`, `ActionResult`.
- Adapter interface: `fetch_ndr_events()`, `get_order()`, `submit_action(action) -> ActionResult` (confirmed / rejected /
  pending / unsupported), `verify_webhook(headers, body)`.
- Adapters: `mock`, `csv_import`, `generic_rest`, `shopify`, `unicommerce`, courier aggregators (Shiprocket/Delhivery etc.).
  Each ships with a mock first.
- **Rule:** the call script may only say "your delivery has been rescheduled" if `ActionResult.status == confirmed`.
  Otherwise it says "I have recorded your preference and shared it with the delivery team."

### 2.4 Telephony layer (`backend/app/telephony/`)
- `TelephonyProvider` interface: `place_call()`, `hangup()`, `transfer()`, `send_dtmf()`, `parse_status_webhook()`,
  `open_media_stream()`; capability flags (recording, transfer, bidirectional streaming).
- `MockTelephonyProvider`: simulates ring/no-answer/busy/answer and streams synthetic customer audio (TTS-generated test
  utterances) into the voice engine — this is how we test end-to-end at ₹0.
- Hard safety switch: `TELEPHONY_LIVE_CALLS_ENABLED=false` by default; live providers refuse to dial unless the switch is
  on **and** the destination is on an approved test list (until production approval).

### 2.5 Voice engine (`backend/app/voice/`) — built in Phase 7
What exists: `audio.py` (16 kHz frames, G.711 μ-law, phone-line simulation), `vad.py` (energy VAD, adaptive noise
floor, end-of-turn after 700 ms quiet, 15 s cap), `services.py` (ASR/TTS interfaces: OracleASR + MockTTS test doubles,
WhisperASR with loop guards, Windows SAPI voices), `session.py` (VoiceCall: one 20 ms frame in, one out; barge-in,
silence and max-duration guards; compute time inserted as dead air so measured gaps are real), `customer.py`
(simulated customer with reaction delays, barge-ins, silence, noise), `telephony/simulated.py` (provider used by the
scheduler; personas chosen per phone number). The engine never touches the database; the scheduler applies its tool
calls with `apply_call_result`.

Decision (Phase 7): our own small pipeline instead of Pipecat for now. Reasons: our dialog engine is turn-based and
deterministic, tests run a 3-minute call in milliseconds on a virtual clock, and there is no live telephony to plug in
yet. Pipecat (BSD-2) stays the plan for the live-call transport (provider WebSocket media streams, streaming ASR/TTS)
once a telephony provider is approved; `VoiceCall.tick()` is the seam where it plugs in.

Original plan (kept for the live step):
- Built on **Pipecat** (open-source, BSD-2) pipelines — it already provides frame-based streaming, interruption handling,
  and serializers for Indian telephony providers' WebSocket media streams. Our own ASR/TTS/NLU are plugged in as Pipecat
  services. (Final decision after Phase 0 research check; LiveKit Agents is the fallback.)
- Stages: telephony audio (8 kHz μ-law) → resample 16 kHz → Silero VAD → streaming ASR → dialog manager (state machine +
  NLU) → text normalizer (numbers, dates, Hinglish) → streaming TTS → resample/encode → telephony.
- Barge-in: if VAD detects customer speech while TTS is playing, TTS is cancelled.
- Dialog manager is a deterministic **state machine** (greeting → purpose → capture intent → confirm → close/escalate),
  with the small LLM used only for understanding (intent + slots), not for free-form talking. This keeps responses short,
  safe, and compliant, and makes latency predictable.
- Guards: silence timeout (re-prompt ×2 then close), max call duration, repeated-question detection, low-confidence →
  confirm or escalate, explicit "agent"/"insaan se baat" → human transfer.
- Output: `CallOutcome {intent, slots (date, address_change, reason), confidence, confirmed, transcript, escalated}`.

### 2.6 Conversation intelligence (`backend/app/agent/`)
Built in Phase 6 on the owner's agent kit (`ai_lab/agent_kit`, loaded from its SQL; never copied into code):
`kit.py` (loader) → `nlu.py` (what did the customer mean: intent, date, slots, emotion, language) → `engine.py`
(the call script as a state machine with the kit's rules) → `tools.py`/`platform_tools.py` (the kit's 9 functions:
checked during the call, applied to the database afterwards by `apply_call_result`). The engine never writes to
the database itself, so the same engine runs in tests, the sandbox simulator and (Phase 7) real calls.
Original plan, kept for the later LLM layer:
- Layer 1: fast rule/regex + lexicon matcher for common Hindi/Hinglish phrases ("kal bhej dena", "parso aana") and a
  date parser for relative dates (aaj/kal/parso/somvaar…).
- Layer 2: small open-weight LLM (≤4B, quantized) prompted to return JSON matching a Pydantic schema; later LoRA
  fine-tuned on synthetic + authorized conversations.
- Ensemble: rule result accepted when high confidence; otherwise LLM; disagreement → confirmation question.

### 2.7 AI Training Lab (`ai_lab/`)
- Dataset manager: upload → validate (format, sample rate, duration, corruption, duplicate hash/fingerprint) →
  tag (language, speaker, source, consent/licence record) → immutable dataset version (manifest JSONL + content hashes).
- Training runs are **notebook/job based**: the backend generates a config + dataset manifest, the owner runs the
  provided Colab/Kaggle notebook (free GPU) or, after approval, a paid GPU job; results/metrics are uploaded back.
- Model registry table: name, version, task (asr/tts/nlu), base model, licence, dataset version, training config,
  eval scores, checkpoint URI, hardware needs, status (`candidate|staging|production|retired`). Immutable versions.

### 2.8 Frontend (`frontend/`)
- Next.js (App Router) + TypeScript + Tailwind + shadcn/ui components; TanStack Query for data; role-aware navigation
  for the 23 pages. Brand switcher only for super admins.

## 3. Deployment profiles
| Profile | What runs | Cost |
|---|---|---|
| A. Free development | Local Python + Node (SQLite, in-process queue), GitHub Actions CI with Postgres/Redis, Colab/Kaggle notebooks, mock telephony | ₹0 |
| B. Low-cost pilot | 1 small VM (API + workers + DB), 1 GPU instance on-demand or CPU-only inference if benchmarks allow, 1 approved telephony provider, capped concurrency | approval required — see CLOUD_COST_ESTIMATE |
| C. Production | Managed Postgres + Redis, autoscaled workers, dedicated GPU inference, monitoring, backups | approval required |

Profiles B/C are configuration only until the owner approves.

## 4. Capacity thinking (not a claim)
1,000 attempts/day ≈ 125/hour across an 8-hour window. With ~40% connect rate and ~90 s per connected call, average
concurrency is only ~2–4 calls, peaks maybe 10. So the real question is **per-call latency on modest hardware**, not
massive scale. This will be measured in Phase 9 before any claim is made.
