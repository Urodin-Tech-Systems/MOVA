# MOVA Implementation Log

This log records **actual** work and test execution. A plan or intention is never
recorded as completed work.

---

## 2026-12-05 — Foundation 0.1 verification

### Objective

Complete and verify the engineering foundation: migrations, PostgreSQL roles and
RLS, tenant-isolation tests, frontend shell and CI.

### Work completed

- Installed backend dependencies with `uv sync --extra dev` (Django 5.2.20,
  DRF 3.16.1, psycopg 3.3.9, pytest 8.4.2, pytest-django 4.14.0, ruff 0.17.6).
- Generated initial migrations for `tenants`, `organizations`, `identity`,
  `audit` and `events`.
- Added `config.settings.migrate` so migrations run as `mova_migrator`.
- Added the PostgreSQL RLS migration
  (`tenants/migrations/0002_rls_foundation.py`) with fail-closed policies,
  forced RLS, context functions and runtime grants.
- Added default privileges for future tables created by `mova_migrator`.
- Added `SEED_DATABASE_URL`/`seed` alias and updated `.env.example`.
- Fixed psql `\getenv` variable usage in the init and provisioning scripts.
- Configured database connections with `connect_timeout=5` and `127.0.0.1`
  (avoids Windows IPv6 fallback delays).
- Created local `.env` with random local-only credentials (gitignored).
- Created `tests/unit`, `tests/integration` and
  `tests/security/test_rls_isolation.py`.
- Created the Next.js/TypeScript/Tailwind shell in `apps/web` and installed
  dependencies (`package-lock.json`).
- Created `.github/workflows/ci.yml`.
- Added operations and security documentation:
  `docs/operations/WINDOWS-DEVELOPMENT.md`,
  `docs/operations/COMMANDS.md`, `docs/security/TENANT-ISOLATION.md`.

### Commands executed and results

```text
uv sync --extra dev
  Installed 18 packages (Django 5.2.20, DRF 3.16.1, psycopg 3.3.9, ...)

uv run python apps/api/manage.py check
  System check identified no issues (0 silenced).

uv run python apps/api/manage.py migrate --noinput
  Applied all migrations on SQLite: OK.

uv run python apps/api/manage.py migrate --noinput --settings=config.settings.migrate
  Applied tenants.0002_rls_foundation and all dependencies on PostgreSQL 16: OK.

uv run python apps/api/manage.py seed_development
  Seeded tenant 'demo', organization 'HQ', user 'admin@mova.local'.

uv run python -m ruff check apps/api tests
  All checks passed!

uv run python -m pytest tests/unit tests/integration -q
  10 passed in 0.59s.

uv run python -m pytest -q
  10 passed, 1 skipped in 0.50s.
  (RLS module skipped because RUN_RLS_INTEGRATION was not set.)

$env:RUN_RLS_INTEGRATION="1"; uv run python -m pytest tests/security -q
  7 passed in 1.26s.

npm install (apps/web)
  added 387 packages.

npm run lint (apps/web)
  passed (ESLint 9 flat config via eslint-config-next).

npm run typecheck (apps/web)
  passed.

npm run build (apps/web)
  Next.js 16.5.0 production build succeeded; routes: / (dynamic), /_not-found.

uv run python apps/api/manage.py makemigrations --check --dry-run
  No changes detected.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 env
  Reported Python 3.13.15, uv 0.13.9, Node 24.19.0, Docker 29.7.2,
  Compose v5.5.0; .env present.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 db-provision
  Role provisioning completed idempotently.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 migrate
  No migrations to apply.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 seed
  Seeded tenant 'demo', organization 'HQ', user 'admin@mova.local'.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 test-rls
  7 passed in 1.39s.

powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 check
  ruff passed; 10 passed, 1 skipped; frontend lint, typecheck and build passed.

uv run python apps/api/manage.py check --settings=config.settings.prod
  System check identified no issues (0 silenced).
```

### Final verification (2026-12-05)

- `scripts/powershell/mova.ps1 check`: `ruff` passed; 12 unit/integration tests
  passed, 1 RLS module skipped by design; frontend lint, typecheck and build
  passed.
- `scripts/powershell/mova.ps1 test-rls`: 7 PostgreSQL RLS tests passed.
- HTTP smoke test: `GET /api/v1/health/live` returned 200
  `{"status":"ok","service":"mova-api"}`; `GET /api/v1/health/ready` returned
  200 `{"status":"ready"}`; the production frontend on port 3100 returned 200
  and rendered MOVA, Foundation 0.1 and the live API status.
- Tenant-context hardening added: malformed `X-Tenant-ID` is ignored, and
  suspended tenants are excluded from membership resolution. Two regression
  tests were added; the suite is now 12 unit/integration tests.
- Security review confirmed `mova_app` is `NOSUPERUSER`, `NOCREATEROLE`,
  `NOCREATEDB`, `NOBYPASSRLS`; `audit_events` grants for `mova_app` are
  `SELECT`/`INSERT` only; all seven tenant tables are owned by `mova_migrator`
  with RLS enabled and forced.
- Secret scan of 103 staged files found no known local secret values, no
  token/private-key patterns, no sensitive filenames and no files over 1 MB.
  `.env`, `db.sqlite3`, `.venv`, `apps/web/.next` and `node_modules` are ignored.
- GitHub API verification (stored credential) returned
  `Urodin-Tech-Systems/MOVA`, `private: true`, `visibility: private`,
  `size: 0`, `default_branch: main`.
- Initial push: `git push -u origin main` created `origin/main` at
  `c6e6bd2f42441111d5717e9c0392401b2af4f2f4`; `git ls-remote origin` returned
  the same SHA for `HEAD` and `refs/heads/main`.
- GitHub Actions CI run `47477146077` completed with `conclusion: success` on
  `7aa1db70cd720d8461b04064a3cee4f0e4d04f01`. Both jobs passed:
  `Backend (lint, migrations, tests, RLS)` and
  `Frontend (lint, typecheck, build)`.
- Dependabot reported 11 open alerts (6 high, 5 medium) after the initial
  push, all in DRF `3.16.1` (fixed in `3.18.2`) and pytest `8.4.2` (fixed in
  `9.0.3`). Upgraded to DRF `3.18.3` and pytest `9.2.0`; lint, 12
  unit/integration tests, 7 RLS tests, and the frontend build all passed
  again. Open Dependabot alerts reached 0.
- GitHub Actions CI run `47477387128` then completed with
  `conclusion: success` on `ae995ee47314ef36445cc42ec5dd8117731127a2`; backend
  and frontend jobs both passed.

### Security evidence

- Catalog check confirmed RLS enabled **and forced** on `tenants`,
  `organizations`, `sites`, `tenant_memberships`, `organization_memberships`,
  `audit_events` and `outbox_events`.
- Seven policies exist; membership tables have separate `SELECT` (self-read)
  and `ALL` policies.
- RLS tests prove: fail-closed without context; tenant A cannot read or update
  tenant B rows; cross-tenant inserts are rejected; self-membership reads work;
  `audit_events` UPDATE/DELETE are denied to `mova_app`; outbox rows are
  tenant-isolated.
- No secrets were written to tracked files. `.env` is local and gitignored.
- Dependency advisories were remediated: DRF `3.16.1` and pytest `8.4.2` were
  upgraded to `3.18.3` and `9.2.0`; open Dependabot alerts went from 11 to 0.

### Known issues

- `gh` is not authenticated; Git push authentication works through the stored
  credential manager.
- Docker Desktop WSL integration disabled for Ubuntu.
- PostgreSQL is exposed on host port 5433 because 5432 is used by UTS OpsPilot.
- Console-script shims (`pytest.exe`, `ruff.exe`) are blocked by Windows
  Application Control; use `uv run python -m ...`.
- `next build` updated `apps/web/tsconfig.json` (`jsx: react-jsx` and an extra
  `.next/dev/types` include) as required by Next.js.

### Git

- Git repository initialized on branch `main`.
- Initial commit: `c6e6bd2f42441111d5717e9c0392401b2af4f2f4`
  (`feat: establish MOVA Foundation 0.1`).
- Documentation commit: `7aa1db70cd720d8461b04064a3cee4f0e4d04f01`
  (`docs: record Foundation 0.1 initial push`).
- Security remediation commit: `ae995ee47314ef36445cc42ec5dd8117731127a2`
  (`fix: upgrade DRF and pytest to patched versions`).
- Pushed to `origin` (`https://github.com/Urodin-Tech-Systems/MOVA.git`);
  `main` tracks `origin/main`.
- No force-push was used; the remote was empty before the initial push.
- First CI run was cancelled by the workflow concurrency group when the
  documentation commit followed; the run for `7aa1db7` succeeded.

---

## 2026-12-05 — Foundation 0.1 closure

### Verification

- `scripts/powershell/mova.ps1 check`: `ruff` passed; 12 unit/integration tests
  passed, 1 RLS module skipped by design; frontend lint, typecheck and build
  passed. `scripts/powershell/mova.ps1 test-rls`: 7 PostgreSQL RLS tests passed.
- Live E2E smoke test: API `/api/v1/health/live` returned 200
  `{"status":"ok","service":"mova-api"}` and `/api/v1/health/ready` returned 200
  `{"status":"ready"}`. The frontend on port 3100 returned 200 and rendered
  `Online`, `Foundation 0.1` and `http://127.0.0.1:8000`.
- E2E communication proof: stopping the API changed the same frontend page to
  `Unreachable`; restarting the API changed it back to `Online`.
- `manage.py check`: no issues. `migrate --check` reported no unapplied
  migrations. `showmigrations --plan` showed all 25 migrations applied.
- PostgreSQL data: 1 tenant (`Demo Tenant`), 1 organization (`Head Office`), 1
  site (`Head Office Site`), 1 user (`admin@mova.local`), 1 tenant membership,
  1 organization membership, 0 audit events and 0 outbox events. The seed
  command completed idempotently.
- Git audit: 103 tracked files; `.env` ignored; only `.env.example` files are
  tracked. Five local secret values were checked against tracked files with no
  matches; no private-key or token patterns were found.
- GitHub API: `Urodin-Tech-Systems/MOVA`, `private: true`,
  `visibility: private`, `default_branch: main`. `git ls-remote` and
  `git fetch` succeeded. Before the closure commit, remote and local `main`
  both pointed to `f33fc47` with zero divergence and five expected commits.
- `next dev` generated `apps/web/AGENTS.md` and rewrote the generated
  `apps/web/next-env.d.ts` dev import paths. The generated file was removed and
  ignored; `next-env.d.ts` was restored to its committed build version.

---

## 2026-12-05 — Phase 1, Increment 1.1

### Implementation

- Added session authentication endpoints: login, logout and session/CSRF. Login
  and logout enforce CSRF; the session endpoint sets the CSRF cookie.
- Added tenant and organization context resolution that accepts client
  selectors only when they match active memberships; suspended tenants are
  excluded and malformed selectors fail closed where required.
- Added the deny-by-default authorization engine: permission registry, system
  roles, tenant and organization access scopes, role permissions, role
  assignments, delegations and explicit platform-admin assignments.
- Added role, role-permission, role-assignment and permission-catalogue APIs.
  Privilege escalation is blocked by requiring the actor to already hold every
  permission being granted, including permissions added to an existing role.
- Corrected organization-scoped role and assignment commands to establish the
  matching organization database context, so PostgreSQL RLS permits the
  operation. Organization-scoped role listing and assignment revocation also
  use the explicit organization context.
- Added RLS for `roles`, `access_scopes`, `role_permissions`,
  `role_assignments` and `delegations`; `permissions` and
  `platform_admin_assignments` are read-only for `mova_app`.
- Updated the seed command to create system roles plus tenant and organization
  assignments idempotently.
- Added drf-spectacular OpenAPI annotations for every API view and enabled
  schema validation in the aggregate check, the Linux check script and CI.

### Verification

- `uv run python -m ruff check apps/api tests`: all checks passed.
- `uv run python apps/api/manage.py spectacular --validate --file <tmp>`:
  schema generated with zero errors and zero warnings.
- `uv run python -m pytest tests/unit tests/integration -q`: 42 passed.
- `uv run python -m pytest -q`: 42 passed, 1 RLS module skipped by design.
- `RUN_RLS_INTEGRATION=1 uv run python -m pytest tests/security -q -rs`:
  13 passed against PostgreSQL as `mova_app`.
- `uv run python apps/api/manage.py makemigrations --check --dry-run`:
  no changes detected.
- Clean-database verification: `migrate` applied all 30 migrations from an empty
  PostgreSQL database, including `authorization.0001`–`0003`, `identity.0002`
  and `tenants.0003`; the RLS suite then passed 13/13 on that database.
- Seed idempotency: running `seed_development` twice left exactly 1 tenant,
  1 organization, 1 site, 1 user, 1 tenant membership, 1 organization
  membership, 3 system roles and 2 role assignments.
- `scripts/powershell/mova.ps1 check`: `ruff`, schema validation, 42 tests,
  frontend lint, typecheck and production build all passed.

### Notes and limitations

- Increment 1.1 was not deployed or released.
- Subsequent Phase 1 increments were not started.
- The clean-database check intentionally used a throwaway database and removed
  it afterwards; the existing development data was not modified or deleted.
