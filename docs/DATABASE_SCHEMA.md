# Database schema (draft — finalized in Phase 1/2, generated from SQLAlchemy models)

Global: `brands`, `users`, `memberships(user_id, brand_id, role)`, `api_keys`, `audit_logs`, `model_registry`, `languages`.
Tenant-owned (all have `brand_id NOT NULL` + RLS): `brand_settings`, `integration_configs` (encrypted creds),
`webhook_endpoints`, `customers`, `orders`, `shipments`, `ndr_events`, `campaigns`, `call_attempts`, `call_turns`
(transcript), `call_outcomes`, `delivery_actions`, `action_results`, `opt_outs`, `consent_records`, `scripts`,
`voice_configs`, `datasets`, `dataset_versions`, `dataset_items`, `training_runs`, `usage_records`, `cost_records`.
Shared base models (open-licensed, no brand data) live in `model_registry` with `brand_id NULL`; brand-fine-tuned models
carry `brand_id`.
