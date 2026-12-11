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

## Slice A authentication/proxy smoke test

The browser talks only to the Next.js web origin; `/api/v1/*` is proxied
server-side (see `apps/web/next.config.ts`). Django requires the web origin
in `DJANGO_CSRF_TRUSTED_ORIGINS` (local `.env`; see `.env.example`).

Prerequisites: PostgreSQL running and seeded, API on `127.0.0.1:8000`, web
production server (`npm run build`, then `npm run start -- -p 3000 -H 127.0.0.1`)
on `127.0.0.1:3000`.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/powershell/smoke-auth-proxy.ps1
```

The script exercises eight steps through the web origin only and exits
non-zero on any failure: (1) anonymous session + CSRF cookie, (2) login
without CSRF token rejected, (3) login with token sets the session cookie,
(4) authenticated session/context, (5) state-changing request through the
proxy, (6) same request without token rejected, (7) foreign organization
selector denied, (8) logout invalidates the session. Credentials are read
from `.env` (`MOVA_DEV_ADMIN_*`) and never printed.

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
