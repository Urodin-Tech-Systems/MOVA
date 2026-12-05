# Command Reference

All commands run from the repository root unless stated otherwise.

## Environment

| Command | Purpose |
| --- | --- |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/env-check.ps1` | Verify Windows toolchain |
| `uv sync --extra dev` | Install backend dependencies |
| `npm ci --prefix apps/web` | Install frontend dependencies |

## Database

| Command | Purpose |
| --- | --- |
| `docker compose up -d db` | Start PostgreSQL 16 |
| `docker compose stop db` | Stop PostgreSQL |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 db-provision` | Create/refresh database roles |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 migrate` | Apply migrations as `mova_migrator` |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 seed` | Seed local development fixtures |

Migrations must run as `mova_migrator`, not `mova_app`. The runtime role is
restricted by row-level security and cannot own schema changes.

## Backend

| Command | Purpose |
| --- | --- |
| `uv run python apps/api/manage.py check` | Django system checks |
| `uv run python apps/api/manage.py makemigrations` | Generate model migrations |
| `uv run python apps/api/manage.py migrate --settings=config.settings.migrate` | Apply migrations |
| `uv run python apps/api/manage.py seed_development` | Seed local fixtures |
| `uv run python apps/api/manage.py runserver 0.0.0.0:8000` | Run API |
| `uv run python -m ruff check apps/api tests` | Lint backend |
| `uv run python apps/api/manage.py spectacular --validate --file schema.yaml` | Generate and validate the OpenAPI schema |
| `uv run python -m pytest tests/unit tests/integration -q` | SQLite unit/integration tests |
| `$env:RUN_RLS_INTEGRATION="1"; uv run python -m pytest tests/security -q` | PostgreSQL RLS tests |

## Frontend

Run from `apps/web` or use `--prefix apps/web`:

| Command | Purpose |
| --- | --- |
| `npm run dev` | Development server |
| `npm run lint` | ESLint |
| `npm run typecheck` | TypeScript |
| `npm run build` | Production build |
| `npm run start` | Start production build |

## Aggregate checks

| Command | Purpose |
| --- | --- |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 lint` | Backend and frontend lint/typecheck |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 test` | SQLite tests |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 test-rls` | PostgreSQL RLS tests |
| `powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 schema` | Generate and validate the OpenAPI schema |
| `bash scripts/bash/check.sh` | CI-equivalent checks (Linux/WSL) |

SQLite is for isolated unit tests only. It is never proof of PostgreSQL or RLS
behaviour.
