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

Errors always look like `{"error": {"code", "message", "request_id"}}`. A brand you do not belong to returns 404.
