# API documentation

Interactive OpenAPI docs: http://localhost:8000/docs (Swagger) and `/redoc` when the backend runs.

## Auth (Phase 2)
JWT bearer tokens for dashboard users; `X-API-Key` for brand machine integrations; HMAC-signed webhooks.

## Endpoints so far
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | /health/live | none | Process is up |
| GET | /health/ready | none | DB (and Redis if configured) reachable; shows profile and telephony mode. 503 if degraded |
