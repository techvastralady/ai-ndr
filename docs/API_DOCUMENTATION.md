# API documentation

Interactive OpenAPI docs: http://localhost:8000/docs (Swagger) and `/redoc` when the backend runs.

## Auth (Phase 2)
JWT bearer tokens for dashboard users; `X-API-Key` for brand machine integrations; HMAC-signed webhooks.

## Endpoints so far
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | /health/live | none | Process is up |
| GET | /health/ready | none | DB (and Redis if configured) reachable; shows profile and telephony mode. 503 if degraded |
| POST | /auth/login | none (rate limited) | Email + password → access token; sets httpOnly refresh cookie |
| POST | /auth/refresh | refresh cookie | Rotates refresh token, returns new access token; reuse revokes the session family |
| POST | /auth/logout | refresh cookie | Revokes refresh token |
| GET | /auth/me | bearer | User, brands, role and permissions per brand |
| POST | /auth/change-password | bearer | Policy-checked; signs out other sessions |
| GET/POST | /brands | bearer (POST: super admin) | List own brands / create brand |
| GET/PATCH | /brands/{brand_id} | brand:view / brand:manage | Brand profile (status change: super admin) |
| GET | /brands/{brand_id}/overview | brand:view | Dashboard metrics (zeros + `data_available=false` until Phase 3) |
| GET/POST | /brands/{brand_id}/members | team:view / team:manage | Team list / add member |
| PATCH/DELETE | /brands/{brand_id}/members/{id} | team:manage | Change role / remove (last admin protected) |
| GET/POST | /brands/{brand_id}/api-keys | api_keys:manage | List / create (key shown once) |
| DELETE | /brands/{brand_id}/api-keys/{id} | api_keys:manage | Revoke |
| GET | /brands/{brand_id}/audit-logs | audit:view | Brand audit trail |
| GET | /admin/audit-logs | super admin | All audit events |
| GET | /integration/v1/whoami | X-API-Key | Which brand a key belongs to |

| GET | /brands/{id}/orders, /orders/{order_id} | orders:view | Orders (phones masked for analysts) |
| GET | /brands/{id}/ndr-events, /ndr-events/{ndr_id} | orders:view | NDRs with calls and actions |
| POST | /brands/{id}/ndr-events/{ndr_id}/actions | orders:manage | reattempt / reschedule / update_address / update_phone / cancel / rto |
| GET / POST / POST | /brands/{id}/privacy/customer?phone=, /privacy/customer/erase `{phone, confirm:"ERASE"}`, /privacy/purge | settings:manage | Data protection: export one customer's data (JSON), anonymise it (number kept on do-not-call), run the retention purge now (also daily in the worker) |
| POST | /brands/{id}/imports/ndr-with-orders | orders:manage | The daily pair in one request: `report` (Delhivery NDR report) + `orders` (store sale-order export, up to 100 MB). Only the report's customers are taken from the export; then the report is imported (`format: delhivery_report+orders`) |
| GET/POST | /brands/{id}/imports/template.csv, /imports/csv | orders:view / orders:manage | CSV template and import report. `/imports/csv` also takes Delhivery's NDR report (.xlsx or .csv, detected from its columns): rows are matched to the store's orders by waybill, then order number, for the phone (`format`, `matched`, `skipped` in the report). It also takes an order export (Shopify/Unicommerce, `format: order_export`): customers, addresses and tracking numbers only, no calls |
| GET/POST/DELETE | /brands/{id}/opt-outs | orders:view / orders:manage / settings:manage | Do-not-call list |
| GET/POST/PATCH | /brands/{id}/campaigns, /{cid}/activate, /pause, /archive | calls:view / campaigns:manage | Campaigns |
| GET | /brands/{id}/campaigns/{cid}/tasks | calls:view | Call queue |
| POST | /brands/{id}/campaigns/{cid}/run-now | campaigns:manage | One scheduler pass (`ignore_window` only with mock) |
| GET/POST/PATCH/DELETE | /brands/{id}/integrations | settings:manage | Credentials write-only; live mode blocked |
| POST | /brands/{id}/integrations/{iid}/sync | orders:manage | Pull NDRs (mock: synthetic) |
| POST | /webhooks/inbound/{integration_id} | signature only | Courier/OMS → us. `X-NDR-Signature: t=..,v1=hmac` (Shopify: `X-Shopify-Hmac-Sha256`) |
| GET/POST/DELETE | /brands/{id}/webhook-endpoints, GET /webhook-deliveries | settings:manage | Us → brand systems, signed |

| GET | /brands/{id}/lab/summary | ai_lab:manage | Datasets, usable hours/text per language, models, storage |
| GET/POST | /brands/{id}/datasets, POST /datasets/{did}/archive | ai_lab:manage | Datasets (licence must be listed) |
| POST | /brands/{id}/datasets/{did}/items/audio, /items/bulk, /items/text | ai_lab:manage | Upload + automatic checks |
| GET/PATCH | /brands/{id}/datasets/{did}/items[/{iid}], GET /items/{iid}/audio | ai_lab:manage | Review, edit, exclude, play |
| GET/POST | /brands/{id}/datasets/{did}/consents, POST /consents/{cid}/revoke | ai_lab:manage | Consent records |
| GET | /brands/{id}/datasets/{did}/readiness | ai_lab:manage | What blocks a new version |
| GET/POST | /brands/{id}/datasets/{did}/versions, GET /versions/{vid}/manifest | ai_lab:manage | Immutable versions (`X-Manifest-SHA256`) |
| POST | /brands/{id}/datasets/synthetic-nlu | ai_lab:manage | Create the synthetic intent dataset + v1 |
| GET | /model-catalog?task= , POST /model-catalog/seed | signed in / super admin | Open-weight model catalogue |
| GET/POST | /brands/{id}/models, POST /models/{mid}/status, PATCH /models/{mid} | ai_lab:manage | Registry (notes only editable) |

| GET/POST | /brands/{id}/benchmarks[?task=], GET /benchmarks/{run} | ai_lab:manage | Import / list benchmark reports |
| POST | /brands/{id}/benchmarks/{run}/register | ai_lab:manage | Register the evaluated base model (not for mock runs) |
| POST | /brands/{id}/agent/sessions | ai_lab:manage | Start a sandbox simulator call (`scenario` or `ndr_event_id`) |
| POST | /brands/{id}/agent/sessions/{sid}/turns | ai_lab:manage | Customer says `text` ("" = silence) → agent reply, notes, tool calls |
| POST | /brands/{id}/agent/sessions/{sid}/audio | ai_lab:manage | Multipart `file` (≤3 MB): transcribed by the local Whisper model, then sent as a turn. Not stored |
| GET | /brands/{id}/calls[?outcome=&limit=&offset=] | calls:view | Call attempts with the agent's outcome fields and transcript (phones masked) |
| GET | /brands/{id}/calls/summary | calls:view | Outcome counts, customer vs courier reason codes, fake attempts |
| GET | /brands/{id}/agent/sessions/{sid} | ai_lab:manage | Current state of a simulator call (30 min lifetime) |
| GET | /brands/{id}/agent/evaluation[?refresh=true] | ai_lab:manage | Agent scores + blind first-run numbers |
| GET | /brands/{id}/agent-settings | brand:view | Script values (kit default, brand value, missing), voice, languages, rates |
| PUT | /brands/{id}/agent-settings | settings:manage | Update any of `agent` (null = kit default), `voice`, `languages`, `rates`; send `version` to avoid overwriting |
| GET | /brands/{id}/usage?days= | reports:view | Attempts, answered, billed minutes per day (brand timezone, today included, never future) |
| GET | /brands/{id}/costs?days= | reports:view | Actual spend (₹0 when all calls are simulated) and an estimate from the brand's own rates |
| POST | /brands/{id}/calls/test | settings:manage | Owner test call to an allow-listed number (live calls must be enabled and approved) |
| GET | /brands/{id}/calls/test/{test_id} | settings:manage | Status, outcome and transcript of a test call |
| POST | /telephony/plivo/answer/{token}, /hangup/{token}; WS /telephony/plivo/stream/{token} | Plivo signature | Called by Plivo only |

Outbound webhook body: `{"event": "...", "created_at": "...", "data": {...}}`; events `ndr.created`,
`ndr.action_updated`, `call.completed`, `ndr.status_changed`. Verify: HMAC-SHA256(secret, f"{t}.{raw_body}").

Errors always look like `{"error": {"code", "message", "request_id"}}`. A brand you do not belong to returns 404.
