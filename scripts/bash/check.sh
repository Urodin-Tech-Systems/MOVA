#!/usr/bin/env bash
# MOVA CI-equivalent checks for Linux/WSL. Requires a migrated PostgreSQL and
# DATABASE_URL/MIGRATION_DATABASE_URL for the RLS suite.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

uv sync --locked --extra dev
uv run python -m ruff check apps/api tests
uv run python apps/api/manage.py spectacular --validate --file /tmp/mova-schema.yaml
uv run python apps/api/manage.py check --settings=config.settings.test
uv run python apps/api/manage.py makemigrations --check --dry-run --settings=config.settings.migrate
uv run python -m pytest -q

if [ "${RUN_RLS_INTEGRATION:-0}" = "1" ]; then
  uv run python -m pytest tests/security -q -rs
fi

npm --prefix apps/web ci
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
