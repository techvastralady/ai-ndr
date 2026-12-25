# Changelog

## [1.0.0-rc14] — 2026-12-25 — Data protection
- Customer data requests (Settings, brand admins only, audited): export everything held about a phone number (JSON),
  and erase it: name, phone, email, address, call transcripts/summaries and receiver names are wiped, pending calls are
  cancelled, open NDRs closed, and the number is kept only on the do-not-call list. Counts and outcomes stay.
- Retention: brand setting "Keep customer details for (days)" (7-730, default 90). Once a day (worker or in-API
  scheduler) call transcripts older than that are cleared and customers whose deliveries are closed and untouched are
  anonymised. "Run clean-up now" in Settings.
- Tests: `tests/test_privacy.py` (export/erase, permissions, tenant isolation, retention).

## [1.0.0-rc13] — 2026-12-25 — Plivo Koyal voice (built, switched off)
- New voice engine `plivo-koyal` (plan B): Hindi lines in Plivo's Koyal voice, English lines in Kokoro Heart when
  installed (else Koyal en-IN). HTTP API as in Plivo's own Pipecat integration (POST /v1/Account/{id}/TTS, Basic
  auth, raw PCM 16-bit). Paid per character, so it is OFF until the owner approves (`KOYAL_ENABLED`, request #8).
  Tested only against a fake Plivo; voice ids come from the Plivo console (`KOYAL_VOICE_HI`, `KOYAL_VOICE_EN`).

## [1.0.0-rc12] — 2026-12-25 — Daily import: NDR report + Unicommerce sale orders
- One upload for the owner's daily pair (NDR queue → "Daily import"): Delhivery NDR report + store sale-order export
  (Unicommerce "Sale Orders" CSV, up to 100 MB). Only the customers of the report's parcels are taken from the export,
  so a full store export is never stored.
- Unicommerce export mapped: Display Order Code, Shipping Address Name/Phone, address and pincode, Tracking Number,
  SKU Name (product), Seller SKU Code, Channel Name (the store, kept with each item), COD written as 1/0, per-item
  Selling Price summed (cancelled items left out, partly prepaid orders net of the prepaid part), Notification Mobile
  as an alternative phone, Excel guard characters (`) stripped.
- The courier's COD amount is used for "how much do I pay?" when a report row matches an order.
- Owner's decision: on calls the agent says the store the customer ordered from (the export's Channel Name), not the
  courier account name. New brand setting "Store names said on calls" (`channel = Name` per line, e.g.
  `mayasilk = Maya Silk`); unlisted stores are tidied ("vrindavan fashion" -> "Vrindavan Fashion"); orders without a
  store use the brand name.
- Dry run on the owner's real files (read only): 1,171 of 36,285 orders kept; 906 of 940 callable parcels (96.4%) get
  phone, address and product name.
- Dev: local mypy pinned below 1.18 (mypy 2.x's compiled librt is blocked by Smart App Control); a query result in
  team.py annotated for both versions.

## [1.0.0-rc11] — 2026-12-24 — Recogniser v2 (private)
- whisper-small-ndr-v2: trained on 5,404 of the owner's calls (29.4 h, 2 epochs, Colab; wiped afterwards). Held-out
  disagreement with the big model 50.1% (v1) → 49.4% (v2): more data helped only a little. Local app switched to v2.

## [1.0.0-rc10] — 2026-12-24 — Order-file import, Heart voice, Sunday-date fix
- Upload an order export (Shopify or Unicommerce, .csv/.xlsx; columns recognised by name; Shopify's one-row-per-item
  export is grouped by order) from the same Import button: it stores customers' phones, addresses and tracking
  numbers only (no calls). Delhivery report rows then find their phone by tracking number or order number. Re-uploading
  updates, never duplicates. Owner's choice: export a file instead of connecting the store.
- English voice: owner chose Kokoro Heart (af_heart); Voice Configuration pre-fills it when Kokoro is selected.
- The voice follows the language of each sentence: English lines use Heart (when Kokoro is installed) even if the
  brand's main voice is Hindi; Hindi lines keep the brand's voice. Same on live calls (`LanguageTTS`).
- Agent lab recognition: Hindi uses `NDR_ASR_MODEL` (local setting, e.g. the private fine-tuned model) or Whisper
  small; English uses Whisper base. `NDR_ASR_MODEL` can now be set in backend/.env.
- Agent lab: hands-free test call on this PC (microphone stays open; turn detection like the phone pipeline:
  0.15 s to start, 0.7 s of quiet to end; barge-in interrupts the agent; 7 s of silence counts as no answer) and an
  optional phone-line sound (300-3400 Hz). Built in a side session; lint, types and build pass; not yet tried in a browser.
- Fix: a customer asking for a Sunday beyond the courier window was offered the Saturday before it (outside the
  window). The Sunday rule now applies only when that Saturday is inside the window; otherwise the latest date is
  offered. Found by a date-dependent test.

## [1.0.0-rc9] — 2026-12-23 — First speech model trained on real calls (private)
- whisper-small-ndr-v1: Whisper small distilled from Whisper large-v3-turbo on 2,404 of the owner's call recordings
  (Colab; files deleted afterwards). Held-out disagreement with the big model 89% → 50%. Model kept private on the PC.

## [1.0.0-rc8] — 2026-12-23 — Natural English voice, faster English recognition
- New voice engine `kokoro-english` (Kokoro-82M, Apache-2.0 weights; female voices af_heart, af_bella, bf_emma,
  af_nicole), selectable in Voice Configuration and allowed on live calls; runtime installed in the local venv only
  (espeak-ng is GPL: licence review before production).
- Whisper base for English turns (`WhisperASR(english_model_id=...)`), Hindi stays on Whisper small. Live calls use it.
- Measured (5 English calls, CPU): real answer p50 3.12 s → 1.96 s; recognition 1.89 s → 0.77 s.

## [1.0.0-rc7] — 2026-12-23 — Delhivery NDR report import
- Import Delhivery's daily NDR report as it is (.xlsx or .csv; detected from its columns) from the NDR queue page.
  The report has no phone numbers: each row is matched to the store's order by waybill, then by order number, and the
  store's customer/address are reused untouched. A report with a phone column works without a store.
- When the last remark is only a status ("Maximum attempts reached"), the reason comes from return_remarks. Not
  imported on purpose (and counted): "Code verified cancellation" (customer confirmed with an OTP) and rows where a
  re-attempt was already instructed. Same parcel + attempt from another source is not duplicated.
- New dependency-free, size-capped .xlsx reader; Excel dates read as IST. Tests: `tests/test_delhivery_report.py`
  (made-up rows, incl. tenant isolation). Dry run on the owner's real report (parse only, nothing imported): 1,226 rows
  read, 0 errors, 286 would be skipped, 940 callable, 0 with a phone in the file.

## [1.0.0-rc6] — 2026-12-23 — Lessons from real calls in the agent
- Re-attempt window counts WORKING days (Sundays skipped unless the brand delivers on Sundays), like the courier's
  own rule ("re-attempt only within the next 3 working days"). Setting `max_hold_days` (default 3) now means working
  days after today.
- Real calls now carry the product name (first order item, "+ N more"), so "which product?" is answered; if an order
  has no item names the agent says the brand name instead of leaving a gap.
- "Nobody came, send it tomorrow": the dispute is kept even when the delivery request wins the sentence, and the
  courier note starts with "DISPUTED: customer says no delivery attempt was made."
- Tests: `tests/test_call_lessons.py`. Agent evaluation unchanged at 144/144.

## [1.0.0-rc5] — 2026-12-23 — Learning from real calls
- Owner's real call recordings (private, never committed) transcribed with Whisper large-v3-turbo (Colab, owner's
  choice; files deleted from Colab afterwards). Findings in the git-ignored `private/` report.
- NLU: English words written in Devanagari (yes/ok/wrong number/reschedule), "नई" alone = no, bare yes/no answers no
  longer borrow an outcome from a longer phrase ("no" ≠ "no cash"). Kit: 16 real phrasings (which product, received,
  open-packet delivery, Hindi nahi aati, confirm later, reschedule karo). Understood customer lines 52% → 55%.
- `.gitignore`: `private/` for the owner's business data.

## [1.0.0-rc4] — 2026-12-23 — Faster replies (free)
- Voice session: recognition starts at the first short pause; replies are spoken sentence by sentence; neutral fillers
  cover slow turns; recognition and speech run as background jobs (worker threads on live calls, virtual clock in
  simulation). New metric: time to the real answer (`answer_gap_ms`) next to time to first sound.
- Measured (English, CPU): first agent sound 2.9 s → 1.2 s (p50); real answer ≈ 0.5–0.8 s faster like for like.
- Demo: agent voice is Windows Zira (female), voice lines are synthesised fresh; the first customer turn is no longer
  dropped from the statistics.
- Colab: Indic Parler-TTS measured on a T4 (2.2× slower than real time: too slow for live calls).

## [1.0.0-rc3] — 2026-12-23 — Hindi voice (evaluation): Priyamvada
- Owner approved downloading an Indian-language voice and chose **Priyamvada** (Piper, female Hindi). Piper voices run
  on this PC's CPU ~14× faster than real time. Evaluation only: their licences are non-commercial (catalogued; not a
  project dependency; live calls refuse the engine).
- Hinglish → Devanagari conversion (`app/voice/hinglish.py`): hand-checked lexicon for the kit's whole vocabulary
  (English loanwords spelled as said in Hinglish), common names, spoken Hindi numbers (dates, amounts in Indian
  grouping, phone numbers digit by digit), phonetic rules for anything else. Every kit reply converts fully.
- `PiperTTS` engine; brand Voice Configuration lists "Hindi voices on this PC"; the simulator reads agent replies in
  the brand's server voice (falls back to a voice on the user's computer).
- `python -m app.voice.demo --hindi --record DIR`: full Hinglish calls (agent Priyamvada, customer Rohan; oracle ASR).
  3/3 correct outcomes; agent voice starts ~0.9 s after the customer stops (without speech recognition time).

## [1.0.0-rc2] — 2026-12-23 — Fix: numpy and psutil are core dependencies
- The voice pipeline (Phase 7) imports numpy, but numpy only came with the optional `bench` extras. On GitHub CI the
  type check has failed since Phase 7, and the production Docker image could not start the API (found by the new
  deploy check). numpy and psutil are now core dependencies; verified in a clean venv with only the CI packages:
  lint, mypy and all 285 tests pass.

## [1.0.0-rc1] — 2026-12-23 — Phase 10: production deployment prepared (nothing deployed)
- `deploy/`: production Docker Compose for one server (Caddy with free automatic HTTPS and security headers,
  Postgres with the app on a non-superuser role so row-level security applies, Redis, backend, frontend, optional
  separate worker and Prometheus), Ubuntu cloud-init (firewall, fail2ban, automatic updates), env template.
- Backups: `deploy/backup.sh` (database dump + stored files, checksums, AES-256 encryption with a passphrase,
  retention) and `deploy/restore.sh` (verifies checksums, asks for confirmation). Tested by a new GitHub workflow
  (`deploy-check.yml`): build, start, check the DB role, back up, delete data, restore, verify.
- Scheduler can run inside the API (`WORKER_IN_API=true`), required for live Plivo calls; the standalone worker now
  refuses to run with Plivo instead of hanging on calls it cannot finish.
- `/metrics` (Prometheus format, token-protected, disabled by default, route templates only, no tenant data) and alert
  rules (API down, error rate, slow API, scheduler stale, call backlog, failing webhooks).
- Backend image: migrations as the owner role, app as the restricted role, proxy headers, writable storage volume.
- Docs: deployment guide for pilot/production, cost plan (≈₹3,000–6,300/month CPU pilot; ≈₹28,600–32,500/month for
  1,000 NDRs/day with a GPU, estimates), compliance review with blocking gaps. Approval request #6 (pilot server).

## [0.9.1] — 2026-12-22 — Plivo live-call connection (built, not switched on)
- Provider comparison (TELEPHONY_PROVIDERS.md): Plivo recommended (₹0.38/min, ₹200/month number, streaming
  included, published KYC). Approval request #5 logged for a demo call (~₹204 + GST if applicable).
- Plivo client (Create Call, V3 signatures, `<Stream>` XML), live provider and audio bridge (8 kHz μ-law ⇄ voice
  pipeline, barge-in clears Plivo's queue, call ends after the agent's last words), signed webhooks and WebSocket,
  owner test-call endpoint.
- New gates: allow-listed numbers only outside production, https public URL and credentials required, real voice
  required, 09:00–21:00, audit trail. Live calls remain impossible in `free_dev`.
- Tested only with fakes (no request to Plivo, no call placed).

## [0.9.0] — 2026-12-22 — Phase 9 (CPU part): load tests
- `python -m app.lab.loadtest day`: a simulated calling day through the real scheduler, agent, courier mock and
  database. 1,000 NDRs → 1,670 attempts, 0 errors, 58.5 ms CPU per attempt, 103 MB peak memory.
- `python -m app.lab.loadtest asr`: Whisper small on CPU with 1/2/4/8 parallel calls: delay 1.8 / 2.9 / 5.2 / 9.7 s,
  throughput flat at ~0.6–0.8 sentences/s.
- PERFORMANCE.md: measured results plus a clearly labelled estimate: this PC could push 1,000 NDRs/day through
  (~2 lines needed) but with 3.5–4.5 s silences before replies, too slow for natural calls.

## [0.8.0] — 2026-12-22 — Phase 8: brand settings, usage and cost analytics
- Migration 0007: `brand_settings` (RLS): per-brand values for the owner's kit settings (agent name, support and
  transfer numbers, human hours, calling window, attempts, hold days, Sunday delivery, open box, UPI, prepaid offer,
  return/refund/cancel policies, call recording), voice choice, enabled languages, cost rates. Validated per field
  (Indian/toll-free numbers, 09:00-21:00 calling window, no "ADD ..." placeholders), versioned against lost updates,
  audited.
- The agent uses them everywhere it runs (simulator, scheduler, simulated calls): the brand's agent name and values
  are spoken, hold days limit the dates offered, last-attempt rule uses the brand's attempts, calls only in enabled
  languages; new campaigns take the brand's calling window. Missing values are listed; the agent still never reads a
  placeholder.
- Usage analytics (per day in the brand timezone, never counting future-dated calls) and cost analytics (actual ₹0
  while all calls are mock/simulated; estimates only from rates the brand enters, with their source note).
- Dashboard: Call Script, Voice Configuration (installed vs not-yet-approved engines), Languages, Usage Analytics,
  Cost Analytics.

## [0.7.0] — 2026-12-22 — Phase 7: voice pipeline and simulated calls
- `app/voice`: 16 kHz frame pipeline with G.711 μ-law phone-line simulation, energy VAD, ASR/TTS interfaces
  (OracleASR/MockTTS test doubles, guarded WhisperASR, Windows SAPI voices), `VoiceCall` with barge-in, silence and
  max-duration guards and honest dead-air accounting, simulated customers (reaction delays, interruptions, silence,
  noise). Own pipeline for now; Pipecat kept for the live telephony step.
- `simulated` telephony provider: personas per phone number, full voice calls through the scheduler; the agent's
  results are applied with `apply_call_result` (outcome fields, delivery request, opt-out, escalation, retry) and
  audited. Never touches a phone network (same safety gate as `mock`).
- Policy fix: a customer cancellation / "never ordered" is escalated for the brand to decide, never sent to the
  courier automatically (same rule as Phase 3).
- Agent fix found with real audio: "Yes, cancel it." (ASR punctuation) is now accepted; evaluation adds a punctuated
  re-run of all held-out scenarios (70/70).
- Real-audio run on this PC (`python -m app.voice.demo --real`): 5/5 English calls correct; response gap p50 2.9 s
  (~3.7 s uncached) — too slow, see PERFORMANCE.md.
- Dashboard: Call History (outcomes, real reasons, transcripts with interruptions), Customer Responses (outcomes,
  customer vs courier reasons), simulator microphone (local Whisper, nothing stored) and spoken replies (local voices
  only). API: `/brands/{id}/calls`, `/calls/summary`, `/agent/sessions/{sid}/audio`.

## [0.6.1] — 2026-12-22 — First real ASR benchmark
- Whisper small (faster-whisper int8, CPU, this PC) on FLEURS test, 100 Hindi + 100 English clips, 3 conditions,
  0 failures. English usable (WER 6% clean, 10% phone line, 16% phone + noise); Hindi not usable (WER 59–69%).
  One noisy Hindi clip looped for ~115 min: live use needs a decode guard. Details in AI_MODEL_EVALUATION.md.
- Report imported into the dashboard (ASR Models → benchmark runs) and linked to the catalogue entry.

## [0.6.0] — 2026-12-22 — Phase 6: conversation engine on the owner's agent kit
- `app/agent`: the owner's kit (`ai_lab/agent_kit`) is loaded straight from its SQL file (17 reasons, 149 intents,
  368 phrases, rules, traps, settings, 55 test cases, 20 conversations). The kit stays the source of truth;
  Docker mounts it read-only (`AGENT_KIT_DIR`).
- NLU without any model download: Devanagari → Hinglish transliteration, spelling normalisation, weighted phrase
  matching, safety detectors (OTP/card, legal, abuse, do-not-call, human, emergency), high-precision patterns,
  last-clause-wins (kit trap 6), listening sounds are not consent (trap 7), tense-aware Hindi/English date parser,
  slots (date, time slot, pincode, phone incl. spoken digits, house number, landmark, moved city, amount).
- Dialog engine: kit call steps (identity → reason → listen → solve → confirm → save → close) and rules R06–R24:
  confirm before saving, save retried once then transfer/callback (R23), Sunday → Monday (R18), courier hold limit
  (R17), last attempt = request only (R07), anger/unclear/turn-limit handling, human hours, no placeholder or blank
  value is ever spoken. The agent says "request saved", never "rescheduled".
- Tools: the kit's 9 functions with a validating executor; `apply_call_result` writes outcomes to the database
  (delivery request via the courier adapter — resolved only on confirmation — opt-out, escalation, callback).
  WhatsApp is recorded only, never sent.
- Migration 0006: call_attempts outcome fields (outcome, actual reason, fake attempt, emotion, reattempt date, time
  slot, receiver, summary, last-attempt request); ndr_events.reason_code (N-code, set at ingest).
- Evaluation (`python -m app.agent.evaluation`): kit test cases 54/54 (1 needs a phone line, Phase 7), kit
  conversations 20/20, held-out sets 40/40 and 30/30 — **but the first untuned runs of the held-out sets were
  31/40 and 22/30; that is the realistic estimate.** Text only, no speech recognition.
- Call simulator API (`/brands/{id}/agent/...`, sandbox) and dashboard page: chat with the agent, see its notes and
  tool calls, evaluation card.
- Benchmark harness: engine smoke test fails fast; a broken-from-the-start engine is a separate test.

## [0.5.1] — 2026-12-22 — Scope change: Hindi, English, Hinglish
- Owner decision: Gujarati is out of scope. Language lists, API validation (brands, campaigns, datasets, CSV import),
  benchmark CLI/notebooks/FLEURS prep and dashboard options are now Hindi + English (Hinglish = "hi").
- Data migration 0005: brand defaults, campaign languages and customer preferences 'gu' -> 'hi' (RLS-safe:
  sets the system bypass so a non-superuser owner does not silently update zero rows). Dataset items untouched.
- Synthetic intent set v2 (`nlu_ndr_v2.jsonl`, 149 items, 18 hard cases incl. 4 new Hinglish ones); v1 removed;
  Gujarati templates kept but not generated.
- Catalogue: notes no longer weigh Gujarati; Gujarati-only IndicConformer rejected; Hindi IndicConformer added with
  the corrected model id `indicconformer_stt_hi_hybrid_ctc_rnnt_large` (the old ids redirect).
- Agent kit (`ai_lab/agent_kit`, owner-provided) recorded as the call-flow source of truth for Phase 6.

## [0.5.0] — 2026-12-22 — Phase 5 (harness; real runs pending approval)
- Benchmark harness `python -m app.lab.bench`: corpus WER/CER with S/D/I breakdown, per-language and code-switched
  groups, latency p50/p95, RTF, model load time, peak RAM; TTS speed, time-to-first-audio and ASR-judge
  intelligibility with a human listening sheet.
- Conditions: clean, telephone (8 kHz μ-law, 300–3400 Hz), pink noise at 10/5 dB SNR, telephone + noise.
- Engine adapters: mock (harness tests), faster-whisper, HF Whisper, NeMo IndicConformer, Indic Parler-TTS,
  Maya 2 Native (unverified until real runs).
- Reports import (`benchmark_runs`, RLS), catalogue auto-link, "register as evaluated base model"; mock runs are
  labelled and cannot be registered. Dashboard comparison tables on ASR/TTS pages.
- Colab/Kaggle notebooks (generated by `scripts/build_notebooks.py`); FLEURS prep downloads data files only.
- Catalogue: Whisper licence recorded as MIT (GitHub) / Apache-2.0 (HF card). 183 tests.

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
