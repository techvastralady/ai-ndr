# Database schema

## Implemented (migration 0001)
| Table | Tenant? | RLS | Notes |
|---|---|---|---|
| brands | root | – | name, slug (unique), status, timezone, default_language |
| users | global | – | email (unique, lowercase), argon2id password_hash, is_super_admin, is_active |
| memberships | brand_id | app-filtered | (user_id, brand_id) unique, role; needed before a brand is selected, so no RLS |
| refresh_tokens | user | – | sha256 token_hash, family_id for reuse detection, expires/revoked |
| api_keys | brand_id | ✅ | lookup id + sha256 hash only; revoked_at |
| audit_logs | brand_id (NULL = platform) | ✅ | actor user/key, action, resource, ip, details JSON |

RLS rule: row visible only if `brand_id = current_setting('app.brand_id')` or `app.rls_bypass = 'on'`
(set per transaction by `app.db.session.set_tenant`). Superusers bypass RLS, so production must connect as a
normal role.

## Implemented (migration 0002, all RLS-protected)
customers (unique brand+phone, is_synthetic) · orders (unique brand+source+external_id) · shipments (unique
brand+courier+awb) · ndr_events (dedupe_key, reason, status, integration_id) · delivery_actions (status confirmed only
from adapter) · campaigns (window, days, attempts, retry, concurrency, daily cap) · call_tasks (queue) ·
call_attempts (masked phone, intent, transcript) · opt_outs · integration_configs (credentials + inbound secret
encrypted) · webhook_endpoints · webhook_deliveries · import_jobs.
All timestamps use `UTCDateTime` (always UTC-aware, also on SQLite).

## Implemented (migration 0003)
datasets (task, source_type, licence, commercial flag) · dataset_items (audio metadata, hashes, fingerprint,
transcript + normalised form, language, speaker, label, split, status, issues) · consent_records (scopes, evidence,
expiry, revocation) · dataset_versions (immutable: manifest key + SHA-256, stats, commercial flag) ·
model_versions (base model, dataset version, config, metrics, checkpoint + SHA-256, status, commercial flag) — all
RLS-protected. model_catalog is global (no brand data), read by all signed-in users, seeded by `app.cli migrate`.

## Implemented (migration 0004)
benchmark_runs (RLS): run_id (unique per brand), task, engine, model_id, catalog link, is_mock, dataset name/licence/
manifest hash, headline metrics, hardware, full report JSON + SHA-256.

## Data migration 0005
Gujarati out of scope: 'gu' language values in brands / campaigns / customers become 'hi'.

## Implemented (migration 0006)
call_attempts + outcome, actual_reason_code (N00–N16), fake_attempt, emotion, reattempt_date, time_preference,
receiver_name, summary, last_attempt_request (written by `apply_call_result`). ndr_events + reason_code (the kit's
N-code, set at ingest from the courier remark map, falling back to our normalised reason).

## Implemented (migration 0007)
brand_settings (RLS, one row per brand): agent (overrides of the kit settings), voice, languages {enabled}, rates
(brand-entered ₹ prices for estimates), version (optimistic locking), updated_by.

## Planned

Global: `brands`, `users`, `memberships(user_id, brand_id, role)`, `api_keys`, `audit_logs`, `model_registry`, `languages`.
Tenant-owned (all have `brand_id NOT NULL` + RLS): `brand_settings`, `integration_configs` (encrypted creds),
`webhook_endpoints`, `customers`, `orders`, `shipments`, `ndr_events`, `campaigns`, `call_attempts`, `call_turns`
(transcript), `call_outcomes`, `delivery_actions`, `action_results`, `opt_outs`, `consent_records`, `scripts`,
`voice_configs`, `datasets`, `dataset_versions`, `dataset_items`, `training_runs`, `usage_records`, `cost_records`.
Shared base models (open-licensed, no brand data) live in `model_registry` with `brand_id NULL`; brand-fine-tuned models
carry `brand_id`.
