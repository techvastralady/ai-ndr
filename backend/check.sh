#!/usr/bin/env bash
# Runs the same backend checks as CI. Usage (Git Bash, from backend/): ./check.sh
set -euo pipefail
PY="${PY:-C:/Users/admin/.venvs/ndr-backend/Scripts/python.exe}"
"$PY" -m ruff check .
"$PY" -m ruff format --check .
"$PY" -m mypy app
"$PY" -m mypy app --platform linux  # CI runs on Linux: platform-specific code type-checks differently
DATABASE_URL="sqlite+aiosqlite:///./storage/check.db" "$PY" -m alembic upgrade head >/dev/null
DATABASE_URL="sqlite+aiosqlite:///./storage/check.db" "$PY" -m alembic check
rm -f storage/check.db
"$PY" -m pytest -q -W error::DeprecationWarning
