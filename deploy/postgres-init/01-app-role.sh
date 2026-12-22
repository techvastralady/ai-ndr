#!/bin/sh
# Runs once, when the database volume is first created. Creates the NON-superuser role the app connects as:
# PostgreSQL superusers bypass row-level security, so the app must never connect as one.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$POSTGRES_APP_PASSWORD" <<'SQL'
CREATE ROLE ndr_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT USAGE ON SCHEMA public TO ndr_app;
-- Tables and sequences created later by migrations (as the owner role) are granted automatically.
ALTER DEFAULT PRIVILEGES FOR ROLE ndr IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ndr_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ndr IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO ndr_app;
SQL
