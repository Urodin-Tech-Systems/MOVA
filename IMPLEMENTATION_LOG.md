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

---

## 2026-12-11 — Baseline re-verification and documentation corrections

### Decisions recorded

- Repository visibility: MOVA is **intentionally public** (owner decision,
  2026-12-11). Earlier entries recording `private: true` were accurate when
  made and are not rewritten; current status is maintained in
  `PROJECT_STATUS.md`. A fresh scan found no secrets in tracked files.
- `apps/web/next-env.d.ts` is preserved exactly as found (modified generated
  file); it was not restored, overwritten or untracked.
- Architecture v2.0 remains authoritative; no architectural redesign.

### Verification executed (2026-12-11)

- `manage.py check`: no issues. `makemigrations --check --dry-run`: no
  changes detected. `migrate --check` (migrator settings): all migrations
  applied on the local PostgreSQL volume.
- `ruff check apps/api tests`: all checks passed.
- `pytest tests/unit tests/integration -q`: 42 passed.
- `pytest tests/security -q` with `RUN_RLS_INTEGRATION=1`: 13 passed against
  PostgreSQL 16 as `mova_app` (local `mova-db-1` container started via
  Compose for this check).
- `spectacular --validate`: passed with zero errors/warnings.
- Frontend `npm run lint` and `npm run typecheck`: passed. Production build
  was not re-run locally (it rewrites generated files); build remains covered
  by remote CI.
- Remote CI verified via GitHub API: run `47543533405` (CI) succeeded on
  `7318053`; runs `47543537129` and `48066514470` (dependency graph updates)
  also succeeded on the same SHA. `git ls-remote` confirmed
  `origin/main` == local HEAD.

### Documentation corrections (no code changes)

- `PROJECT_STATUS.md`: Increment 1.1 recorded as verified in remote CI;
  current public-visibility decision recorded; WSL Docker blocker replaced
  with the verified PowerShell Docker note; next action updated.
- `docs/implementation/ROADMAP.md`: Phase 0 and Phase 1 statuses corrected
  (remote CI green; Increment 1.2 planned, pending approval).
- `README.md`: repository stage corrected from Foundation 0.1 to Phase 1,
  Increment 1.1.

### Limitations

- No application feature work, migrations, commits or pushes were made.
  Increment 1.2 was investigated and planned only; its engineering plan and
  ADR-014/ADR-018 proposals require owner review before BUILD.

---

## 2026-12-11 — Phase 1 Increment 1.2 Slice A (auth proxy/frontend)

Branch: `feature/1.2a-auth-proxy` (not committed, per owner instruction).
The pre-existing `apps/web/next-env.d.ts` modification is preserved.

### Implemented

- Next.js same-origin rewrite: `/api/v1/*` proxied server-side to
  `MOVA_API_BASE_URL` (server-only env, default `http://127.0.0.1:8000`).
- Django `CSRF_TRUSTED_ORIGINS` from `DJANGO_CSRF_TRUSTED_ORIGINS` env
  (`.env.example`: local web origins). Without it Django rejects proxied
  browser requests whose Origin names the web origin.
- Login page (`app/login`), browser auth client (`lib/auth-client.ts`:
  session bootstrap, CSRF header from the `csrftoken` cookie, same-origin
  credentials, no token storage), auth bar with sign-in/sign-out and
  session bootstrap on the home page.
- Tests: `tests/integration/test_csrf_trusted_origins.py` (trusted origin
  accepted with token, untrusted rejected, trusted origin still requires
  token). Smoke procedure: `scripts/powershell/smoke-auth-proxy.ps1`,
  documented in `docs/operations/COMMANDS.md`.

### Verification executed

- `manage.py check`: no issues. `ruff`: all checks passed.
- `pytest tests/unit tests/integration -q`: **45 passed** (42 existing + 3 new).
- Frontend `lint`, `typecheck`, `build`: exit 0 (routes `/`, `/login`).
- Eight-step smoke test through `http://127.0.0.1:3000` only: **8/8 PASS**
  (anon session/CSRF cookie; no-token login 403; token login 200 + session
  cookie via proxy; authenticated context; site create via proxy 201;
  no-token create 403; foreign org selector 403; logout 204 + session gone).

### Security decisions / verified facts

- Session cookie: HttpOnly, SameSite=Lax, DB-backed. Verified effective
  settings: `SESSION_COOKIE_AGE=1209600`, `SESSION_SAVE_EVERY_REQUEST=False`
  — expiry is set when the session is created/modified (login), **not**
  refreshed on every request; do not assume sliding renewal. Logout flushes
  the server-side session. `csrftoken` cookie is JS-readable by design and
  carries the CSRF header value; no credentials/tokens in client storage.
- CORS remains unsupported for direct cross-origin browser calls by design;
  the supported topology is the same-origin proxy proven above.

### Safeguards recorded for later slices (owner conditions)

1. Slice D (departments): hierarchy mutations need a concurrency-safe
   locking strategy proven by opposing concurrent reparenting tests —
   locking only the two endpoint rows is not assumed sufficient.
2. Slice D: review the cycle trigger for inserts, updates and recursive
   traversal; no arbitrary depth cap without architectural justification.
3. Slices C/D: permission migrations must preserve custom role assignments,
   be idempotent, respect tenant boundaries, and document rollback.
4. Session expiry: rely on the verified settings above, not assumed
   sliding behaviour; revisit if `SESSION_SAVE_EVERY_REQUEST` changes.

### Limitations

- Slice A only: no authenticated shell (Slice B), organization profile,
  departments or sites UI yet. Not committed or pushed.

---

## 2026-12-12 — Increment 1.2 Slice A merged; CI-1 CI foundation

### Slice A merge (verified)

- PR #1 (`feature/1.2a-auth-proxy`, commit `9aafc9a`) merged into `main`;
  merge commit `0d54cf6`. Local `main` updated to `0d54cf6`.
  `apps/web/next-env.d.ts` was not committed in PR #1.

### CI-1 implemented on `chore/ci-foundation`

Commit: `35daa84b3f7b3209f3e9317052de7c3e71505149`
(`ci: project-wide CI foundation (CI-1)`), 6 files, +164/−6.

- `.github/workflows/ci.yml`: preserves push (`**`) and pull-request
  triggers and stable job names `Backend (lint, migrations, tests, RLS)` and
  `Frontend (lint, typecheck, build)`; adds Django `check`
  (`config.settings.test`) and `makemigrations --check --dry-run`
  (`config.settings.migrate`) steps; uploads OpenAPI schema artifact
  (30-day), report-only coverage artifact (30-day, no blocking threshold),
  and Next.js build artifact (7-day); concurrency group now includes the
  workflow name. PostgreSQL 16 service, mandatory RLS tests, lint,
  typecheck, and build unchanged in effect.
- `.github/workflows/security.yml` (new, advisory): pull-request and weekly
  Monday 06:00 UTC triggers; `pip-audit` over `uv export --extra dev`
  requirements, `npm audit --audit-level=high`, and Gitleaks secret scan;
  jobs use `continue-on-error` so findings are advisory, not merge blockers.
- `.github/dependabot.yml` (new): weekly `uv` (`directory: "/"`) and `npm`
  (`/apps/web`) updates, minor/patch grouped, limit 5 open PRs each;
  security updates use Dependabot defaults for supported ecosystems.
- All actions pinned to immutable SHAs verified via the GitHub API:
  checkout `11bd719…` (v4.2.2), setup-uv `4959332…` (v6.6.0),
  setup-node `49933ea…` (v4.4.0), upload-artifact `ea165f8…` (v4.6.2),
  gitleaks-action `ff98106…` (v2.3.9). Readable version comments retained.
- `scripts/bash/check.sh` and `scripts/powershell/mova.ps1` (`check` action):
  added the same Django system and migration consistency checks; all
  existing steps preserved. Bash syntax checked with `bash -n`; PowerShell
  parsed with the PowerShell AST parser — both OK.
- `CHANGELOG.md` (new): Keep a Changelog structure, `[Unreleased]` notes
  CI-1 and Slice A; no release tag created (candidate `v0.2.0` after 1.2).

### Verification executed (2026-12-12, local)

- YAML parse: `ci.yml`, `security.yml`, `dependabot.yml` — OK.
- `manage.py check --settings=config.settings.test`: no issues.
- `makemigrations --check --dry-run` (migrate settings): no changes.
- `ruff check apps/api tests`: all checks passed.
- `spectacular --validate`: exit 0.
- `pytest tests/unit tests/integration -q --cov...`: **45 passed**;
  coverage 85% total, `coverage.xml` generated (gitignored, not committed).
- `RUN_RLS_INTEGRATION=1 pytest tests/security -q -rs`: **13 passed**
  against local PostgreSQL 16 (Compose `mova-db-1`).
- Frontend `lint`, `typecheck`, production `build`: exit 0 (routes `/`,
  `/_not-found`, `/login`).

### Protected file recovery

- The production build regenerated `apps/web/next-env.d.ts` to its committed
  build form (hash `1862AC4B…`), replacing the pre-existing dev-path
  modification. The pre-build backup (`%TEMP%\mova-next-env-backup.d.ts`,
  hash `0F706298…`) was copied back byte-for-byte; hashes match. The file
  remains unstaged and uncommitted on `chore/ci-foundation`.

### Limitations / pending

- Branch pushed to `origin/chore/ci-foundation` (tracking verified locally);
  an `ls-remote` re-check failed with a network connection error and was
  not retried repeatedly.
- GitHub `gh`/API access is unavailable in this workspace (invalid stored
  token / connection forbidden), so the PR was **not** created by the agent
  and no remote CI run has been verified yet. Manual PR creation required:
  `https://github.com/Urodin-Tech-Systems/MOVA/compare/main...chore/ci-foundation?expand=1`
- Do not claim CI-1 complete until the PR's remote CI passes and it merges.
  Slice B has not started.

### PR #2 verification and post-merge fixes (2026-12-12)

- Owner created PR #2 manually (`ci: establish project-wide CI foundation`,
  base `main` at `0d54cf6`, head `chore/ci-foundation` at `42b3832`) and merged
  it; merge commit `96e27efbddc50005de3ce2ce86bbe0a51ecadf25` is on
  `origin/main`. PR diff: 2 commits, 9 files, +261/−13.
- Remote CI run `48954150930` on `42b3832`: **success** — Backend and Frontend
  jobs both succeeded. Artifacts verified downloadable: `openapi-schema`
  and `coverage-report` (both not expired).
- Advisory security run `48954150987`: workflow conclusion **success**;
  Dependency audit job passed all steps; Secret scan step failed at job
  level but `continue-on-error` kept the workflow advisory (not a merge
  blocker). Local Gitleaks v8.30.1 scan of the full history (17 commits):
  **no leaks found** — the remote step failure was the gitleaks-action
  licensing/activation failure for organization-owned repositories, not a
  secret finding.
- Defect found: `nextjs-build` artifact was not uploaded (`total_count: 2`
  on the run) although its upload step reported success — upload-artifact v4
  excludes hidden paths by default and `.next` is hidden.
- Fixes applied on `chore/ci-foundation` (follow-up PR required):
  security workflow now installs Gitleaks v8.30.1 binary with pinned SHA256
  `551f6fc8…` verification and runs `gitleaks detect --redact` directly;
  frontend artifact upload sets `include-hidden-files: true`. YAML re-parsed
  OK. Local `main` updated to `96e27ef`; `apps/web/next-env.d.ts` remains
  unstaged/uncommitted with its recovered pre-existing modification.

### PR #10 merge (2026-12-13, recorded retrospectively)

- CI-1 follow-up fixes merged via PR #10 (merge commit
  `15764f9`), establishing the base for Slice B. Short SHA verified in
  `git log` against `origin/main` during Slice B closeout.

### Increment 1.2 Slice B — implementation, verification and merge (2026-12-13)

- Scope (approved): session provider and authentication state management;
  authentication route guard; application shell and navigation; tenant and
  organization context switching; dashboard foundation; same-origin API
  access; login Content-Type fix and regression tests; Vitest configuration
  and frontend CI test integration. No backend changes.
- Branch `feature/1.2b-app-shell`; commit
  `63bd880` ("feat: implement Increment 1.2 Slice B application shell and
  session management"); 17 files changed. PR #11
  (https://github.com/Urodin-Tech-Systems/MOVA/pull/11) merged into `main`;
  merge commit `8426f1c6a80dbd83fb0d185ffde9dda97b5cf175`
  (2026-12-13T05:40:52Z). Local `main` fast-forwarded and verified
  synchronized with `origin/main`.
- Security properties: backend remains the authorization authority
  (frontend gating is presentation only); context selectors are accepted
  only from the server session payload and re-validated server-side;
  context switches clear previous-context data until revalidation;
  HTTP 401 clears authentication while HTTP 403 preserves a valid session;
  no tokens stored client-side; no upstream API URL exposed to the browser.
- Local verification executed (Windows, 2026-12-13): `npm run test`
  (Vitest) — **3 files, 19 tests passed**; `npm run lint` — passed;
  `npm run typecheck` — passed; `npm run build` — passed. Backend local
  re-run was blocked by a sandbox venv lock failure (broken local venv
  interpreter link; uv python lock access denied); backend code is
  unchanged by Slice B, and backend evidence was obtained from required
  GitHub CI on PR #11.
- Remote CI on PR #11: **all checks passed** — Backend (lint, migrations,
  tests, RLS) pass; Frontend (lint, typecheck, build, incl. new test step)
  pass; advisory Dependency audit and Secret scan pass. PR state MERGED,
  mergeable MERGEABLE before merge; no branch-protection bypass, no
  force-push, no production deployment.
- Remote visibility precondition: repository `Urodin-Tech-Systems/MOVA`
  visibility verified via `gh repo view` as PUBLIC, which is the recorded
  owner decision (2026-12-11; see entry above). No secrets are tracked;
  push proceeded under that decision plus explicit task authorization.
- Protected file: the production build regenerated
  `apps/web/next-env.d.ts`; it was restored byte-for-byte to the expected
  pre-existing local modification (SHA256
  `0F70629890B72A0A82E91972CC032C04B658B26C265373CB711CF576BFBF8FCC`,
  `.next/dev/types/` paths, LF endings with trailing newline). The file
  was excluded from staging and from commit `63bd880`, and its hash was
  re-verified after merge and branch operations.

---

## 2026-12-13 — Increment 1.2 Slice C: Organization Profile Management

Branch: `feature/slice-c-organization-profile`, based on `main`/`origin/main`
at `965ab7a`. Status at this entry: implemented and verified locally;
commit, push, pull request, remote CI and merge are **pending** (recorded
as a follow-up after delivery). `apps/web/next-env.d.ts` (SHA256
`0F706298...`) and `.codex/` are preserved unstaged and uncommitted.

### Implemented

- Organization profile fields added to the existing `Organization` model
  (all nullable, so existing records stay valid): `organization_type`
  (central neutral catalogue in `organizations/models.py`),\n  `registration_number`, `email`, `phone`, `address_line1/2`, `city`,
  `region`, `postal_code`, `country`, `timezone`, `base_currency`,
  `fiscal_year_start_month`, `locale`. Validation: email format,
  ISO 3166-1 alpha-2 country, ISO 4217 currency, IANA timezone,
  fiscal month 1-12, controlled organization type, international phone
  pattern, locale pattern; matching DB check constraints for country,
  currency and fiscal month. No country/currency/timezone defaults are
  imposed. Migration `organizations.0002` (additive only).
- API: `GET`/`PATCH /api/v1/organization/profile`. The target
  organization comes only from verified server-side context
  (middleware membership resolution + `HasActionPermission`); body
  identifiers are never trusted and the writable serializer is an
  explicit allow-list, so `id`/`tenant`/`code`/`status`/timestamps
  cannot change (tampering test included). Platform fields are returned
  read-only; no tenant identifier is exposed.
- Permissions: new sensitive `organization.update`
  (`requires_organization=True`) in the existing registry;
  `organization.read` already existed. Migration `authorization.0004`
  seeds the permission and grants it only to system owner/admin roles.
  Member (read-only) roles do not receive it.
- Audit/outbox: a successful change writes the profile update, an
  `organization.profile.updated` audit event (before/after containing
  only fields that actually changed) and an
  `organization.profile.updated` outbox event in one transaction.
  No-op submissions write nothing; an outbox failure rolls back the
  profile and audit changes (tested).
- Frontend: `/organization` page (identity, contact, address,
  localization, financial sections; loading, empty/unconfigured, error
  with retry, validation, save-in-progress and success states;
  read-only without `organization.update`), same-origin API client
  with CSRF and server-supplied context selectors, stale-data clearing
  on context switch, and a permission-aware Organization navigation
  entry in the shell.

### Migration defect found and fixed

`authorization.0004` initially failed on PostgreSQL with "cannot ALTER
TABLE role_permissions because it has pending trigger events" when
restoring FORCE ROW LEVEL SECURITY after inserting grants in the same
transaction. The migration keeps its atomicity: instead of making it
non-atomic, it runs `SET CONSTRAINTS ALL IMMEDIATE` to flush pending
deferred FK trigger events before restoring FORCE. FORCE RLS is
therefore never weakened, and the seed operations remain idempotent
(`update_or_create` / `get_or_create`).

### Verification executed (local, 2026-12-13)

- Backend: `ruff check apps/api tests` passed; Django `check` passed;
  `makemigrations --check --dry-run` no changes; OpenAPI
  `spectacular --validate` passed.
- Backend tests: 72 passed in chunked runs (13 unit + 21 integration +
  11 authorization API + 27 Slice C profile tests). The Slice C suite
  covers GET/PATCH success, partial update, clearing validated fields
  with empty strings, read-vs-update permission denial, inactive
  membership, missing context, cross-organization and cross-tenant
  denial, tampered identifiers, 13 invalid-value cases, no-op
  no-audit/no-event, audit before/after, outbox atomicity/rollback,
  and model validation.
- PostgreSQL: migrations applied as `mova_migrator` on the local
  PostgreSQL 16 container; RLS suite 13 passed as `mova_app`
  (`RUN_RLS_INTEGRATION=1`); clean-database migration from empty
  verified on a throwaway database (all migrations OK,
  `roles`/`role_permissions` FORCE RLS confirmed `True`,
  `organization.update` seeded, profile columns present, throwaway DB
  dropped); `authorization.0004` reverse to 0003 and reapply to 0004
  verified on the development database.
- Frontend: 29 tests passed (5 files, including new organization
  profile page/client tests and shell navigation), lint passed,
  typecheck passed, production build passed (routes `/`, `/login`,
  `/organization`). The build regenerates `next-env.d.ts`; the
  pre-existing local file was restored byte-for-byte afterwards
  (SHA256 `0F706298...` re-verified) and remains unstaged.
- No tests were skipped in these runs; the RLS module was executed
  (not skipped) because `RUN_RLS_INTEGRATION=1` was set.

### Limitations and next work

- Slice C is not committed, pushed, PR-reviewed, CI-verified remotely
  or merged yet; do not describe it as released.
- PATCH requires an explicit organization selector header (the
  established middleware pattern for non-safe methods); the frontend
  always sends the server-verified active organization.
- No screenshots were captured for this increment; the running UI was
  not exercised against a live seeded backend in this session, so no
  demonstration imagery is claimed.
- Next roadmap work after Slice C delivery: organization hierarchy and
  departments/sites management, then Phase 2 operational modules.

### Portfolio closeout (Slice C milestone)

CV-ready achievement bullets (factual; no external CV/LinkedIn change
was made):

- Delivered Organization Profile Management for the MOVA Django/Next.js
  platform: validated profile model and migration, permission-guarded
  GET/PATCH API resolved from server-verified tenant/organization
  context, and a responsive permission-aware profile page.
- Hardened multi-tenant authorization by adding a sensitive
  `organization.update` permission to the existing registry/role
  system, granted only to system owner/admin roles via an idempotent,
  reversible seed migration.
- Ensured auditable configuration changes: changed-fields-only
  before/after audit events and transactional outbox publication in
  the same database transaction, with no events for no-op updates.
- Diagnosed and fixed a PostgreSQL migration failure caused by pending
  deferred FK trigger events blocking FORCE ROW LEVEL SECURITY
  restoration, preserving migration atomicity.
- Verified with 72 backend tests, 13 real-PostgreSQL RLS tests, 29
  frontend tests, lint/typecheck/build, OpenAPI validation and a
  clean-database migration run.

GitHub presentation assessment (recommendation only; no setting was
changed): the repository is public under Urodin-Tech-Systems by owner
decision. Suggested description: "MOVA — multi-tenant operations
platform (Django + PostgreSQL RLS + Next.js) by Urodin Tech Systems."
Suggested topics: `django`, `postgresql`, `multi-tenant`, `nextjs`,
`row-level-security`, `modular-monolith`. Genuine screenshots should be
added only after capturing the running application shell/profile page
with demo data; none are claimed now. A LinkedIn/pinned-repository
update is reasonable only after the Slice C PR merges with green CI.

---

## 2026-12-13 — Increment 1.2 Slice C post-merge closeout (PR #13 merged)

Branch: `docs/slice-c-closeout`, based on verified `main` at `0708b1b`.
Scope: documentation closeout, genuine local browser evidence, and
merged-branch cleanup only. No new feature, migration, deployment or
architecture change. `apps/web/next-env.d.ts` (SHA256 `0F706298...`,
unchanged before/after) and `.codex/` were preserved unstaged.

### Slice C release evidence (remote, verified via GitHub)

- Push of `feature/slice-c-organization-profile`: exit code 0;
  remote head confirmed `73a9e03d966b384868078d22825bd978373b32d2`.
- PR #13 (https://github.com/Urodin-Tech-Systems/MOVA/pull/13),
  `feat: add organization profile management`, merged
  2026-12-13T13:49:28Z; merge commit
  `0708b1b579e05eb1a3c8ba6d57c073daef9b5092` (merge-commit method, no
  protection bypass). `origin/main` verified at `0708b1b`, which
  contains `73a9e03`.
- GitHub Actions on PR #13 — required checks passed on both the push
  run (49116786914) and the PR run (49117168901): Backend (lint,
  migrations, tests, RLS) pass; Frontend (lint, typecheck, build) pass.
  Advisory checks (non-blocking by design, security workflow) also
  passed on run 49117168844: Dependency audit pass; Secret scan pass.
  These remote results are in addition to, and distinct from, the local
  results recorded in the Slice C entry above (72 backend tests,
  13 PostgreSQL RLS tests, 29 frontend tests, Ruff/Django/migration/
  OpenAPI checks, clean-database migration — all executed locally).

### Local browser verification executed (2026-12-13, this closeout)

- Existing supported setup reused: PostgreSQL 16 via `compose.yaml`
  (`mova-db-1`, already running before this task and left running;
  host port 5433), `mova.ps1 migrate` (no migrations to apply),
  `mova.ps1 seed` (idempotent; tenant `demo`, organization `HQ`,
  user `admin@mova.local`), Django `runserver 127.0.0.1:8000` and
  Next.js dev server `127.0.0.1:3000`, both started by this task and
  stopped afterwards (listener processes on 8000/3000 confirmed gone).
  Backend health: `GET /api/v1/health/live` 200 `{"status":"ok",...}`;
  `/health/ready` 200 `{"status":"ready"}`; frontend `GET /` 200.
- Inspected in a real (headless Chrome) browser against the running
  application: anonymous login page; authenticated dashboard for the
  seeded development administrator (server-verified context
  Demo Tenant / Head Office (HQ), API Online, 14 permissions in
  context including `organization.update`; navigation marks Sites,
  Roles & assignments and Audit as Planned, which is accurate — they
  are not implemented as pages yet); organization profile page in its
  as-seeded unconfigured state; then demo values entered through the
  real profile form (email `hq@mova.local`, city Blantyre, country MW,
  timezone Africa/Blantyre, locale en-MW, base currency MWK) and saved
  with the form's Save action — page reported "Organization profile
  saved.", the API log shows `PATCH /api/v1/organization/profile 200`,
  and a subsequent `GET` returned the persisted values. The seeded
  local development administrator password was temporarily reset to
  log in for this verification and restored from `.env` afterwards
  (value never printed, committed or reported). The demo profile
  values above now exist only in the local development database.
- The in-app browser/CUA host was unavailable in this environment, so
  screenshots were captured with the already-installed Chrome in
  headless mode (1440x900) driven by script — no unrelated tooling was
  installed, and no image was fabricated or AI-generated.

### Genuine screenshots (local dev environment, seeded demo data)

- `docs/implementation/screenshots/login-anonymous.png` — anonymous
  Sign in to MOVA page (Slice A login, real running app).
- `docs/implementation/screenshots/dashboard-authenticated.png` —
  authenticated Slice B shell/dashboard: server-verified tenant/org
  selectors, Online API card, permission chips incl.
  `organization.update`, Planned labels on unimplemented nav items.
- `docs/implementation/screenshots/organization-profile-unconfigured.png`
  — Slice C `/organization` page as seeded: "No profile details are
  configured yet", platform-controlled code/status, empty fields.
- `docs/implementation/screenshots/organization-profile-configured.png`
  — same page after saving demo values through the real form
  (contact/address/localization/financial sections populated).
  This supersedes the Slice C entry's "no screenshots captured"
  limitation, which was accurate when written; the earlier entry is
  preserved unedited for history.

### Branch cleanup (verified before deletion)

- Inventory at start: local `main`, `feature/slice-c-organization-profile`
  (checked out); remote `main`, `feature/slice-c-organization-profile`,
  and 7 Dependabot branches with OPEN PRs #3–#9; default branch `main`
  (active `main` ruleset).
- Deleted: local `feature/slice-c-organization-profile` via safe
  `git branch -d` and remote via `--delete` (no force) — verified
  fully merged (`73a9e03` is an ancestor of `origin/main`, zero unique
  commits, PR #13 MERGED). 1 local + 1 remote deletion.
- Retained: `main` (default, ruleset-protected) and all 7 Dependabot
  branches (open PRs #3–#9, unmerged — left for separate dependency
  review). After prune, remote branches are `main` + 7 Dependabot;
  no open PR was affected.

### Limitations remaining

- Slice C is merged, not deployed or released. Production settings and
  container deployment remain planned/unverified.
- Browser verification covered login, dashboard and organization
  profile view/edit with the seeded administrator account. Read-only
  (no `organization.update`) browser behaviour and validation-error
  display were covered by the automated frontend/backend suites, not
  re-driven manually in this closeout.
- PATCH still requires the explicit organization selector header
  (established middleware pattern; the frontend always sends the
  server-verified active organization). No mobile-viewport screenshots
  were captured.

---

## 2026-12-13 - Architecture v2.1 consolidation, module strategy and roadmap revision (documentation only)

Branch: `docs/architecture-v2.1-consolidation`, based on verified `main`
`8dea00c1b459a2c29adbf7e01e6795c427a19e80` (PR #14). **Documentation-only:**
no application code, models, migrations, APIs, permissions, frontend,
schemas, seed data, deployment or CI workflow files changed. D1 was
planned (hand-off) but **not started**. Protected local changes preserved
unstaged and unmodified: `apps/web/next-env.d.ts`, `.codex/`.

### Source documents inspected (complete)
Architecture v2.0 (925 lines, preserved unchanged); the organisational-
authority/workflow discovery proposal (1,190 lines, previously untracked -
now included with reconciliation header); ROADMAP; PROJECT_STATUS;
IMPLEMENTATION_LOG; README; ADR-REGISTER (ADR-001..027). Code/tests inspected
only to verify status: no unit/workflow/delegation-API surfaces exist;
`Delegation` whole-bundle evaluation confirmed in
`authorization/services.py` with no route in `api/urls.py`; `AccessScope`
tenant/org/self only with inert `include_descendants`; `Site` bare probe.

### Decisions recorded
- New authoritative `MOVA_Enterprise_System_Architecture_v2.1.md` (v2.0 kept
  as historical baseline) + `MODULE-CATALOGUE.md` (single detailed catalogue:
  Platform Core mandatory + six optional business groups; distinguish module
  vs capability vs integration; three control levels - platform availability,
  tenant entitlement, organisation activation - ADR-035).
- ADR-028 structure/typed relationships; ADR-029 scopes/inheritance/RLS
  deferral; ADR-030 delegation redesign (**no delegation API until
  implemented+tested**); ADR-031 approval authority; ADR-032 workflow
  definitions/snapshots/execution hand-off; ADR-033 **placements + recursive
  CTE, closure table deferred with evidence-based revisit trigger**;
  ADR-034 config governance tiers (supersedes ADR-025); ADR-035 catalogue/
  entitlement/activation; ADR-036 ownership/integration (incl. Timesheets as
  approved-effort record - not payroll/GL; Payroll future domain, Finance-
  owned postings, no hard-coded jurisdiction rules; Projects first-class).
- Proposal Q1-Q8 resolved (recorded in proposal reconciliation header +
  respective ADRs); proposal corrected where v2.1 prevails (projects not a
  permanent unit type; no UnitClosure in D1).
- ROADMAP resequenced: next is Increment 1.2-D1 (plan:
  `docs/implementation/D1-ORGANISATIONAL-STRUCTURE-FOUNDATION-PLAN.md`),
  then D2 scopes, D3 authority/delegation, D4 workflow definitions,
  module controls; execution with first consuming domain + Finance
  foundations in Phase 2; Payroll last/future. Nothing marked complete
  without evidence; Architecture v2.1 Section 12 records implemented vs
  planned at `8dea00c`.

### Validation executed (this entry's work)
- Markdown link + code-fence validator (uv python, temporary script removed):
  **passed after fixing ADR-028..036 register links** (initial run found the
  zero-padding defect; fixed and re-ran clean). All relative links in changed
  docs resolve; fences balanced. Mermaid blocks reviewed syntactically by
  inspection (no mermaid CLI in repo; stated limitation).
- Mojibake repair: proposals file double-encoding (from PowerShell ANSI read)
  detected (220 markers) and repaired to clean UTF-8 (0 markers); two files
  restored from git and re-edited via UTF-8 python to avoid recurrence.
- `git diff` inspection: v2.0 untouched; changed set is documentation only
  (enumerated in PR). No test suite was run - none is applicable to a
  docs-only change beyond CI on the PR (link/fence validation above was
  executed locally).

### Remaining risks / deferred
ADR-020 durable worker (blocks execution timers), ADR-014 auth/SSO, ADR-019
object storage, ADR-026 offline sync, ADR-027 deployment profiles remain
open. Unit-level RLS (ADR-029) and closure table (ADR-033) deferred with
named revisit triggers. Timesheet/Payroll statutory and donor-rule packs
require specialist validation before any implementation claim.

---

## 2026-12-14 — Increment 1.2-D1 Organisational Structure Foundation (D1.1–D1.7)

### Objective and starting point

Complete the approved D1 foundation from the actual working tree. Inspection
found a substantial uncommitted previous-session implementation on branch
`feature/d1-org-structure` (based on `main` `7e54595`); it was audited file by
file against the D1 plan, completed where broken, and not recreated. Known
defects found and fixed in this session: frontend lint failure
(`react-hooks/set-state-in-effect` on the structure page, refactored to the
established organization-page pattern with `reloadKey` + cancelled-flag fetch),
a stray generated `d1-schema.yaml`/`package.json` at repo root (removed,
untracked scratch), and hardening gaps (below). Protected local items
preserved unstaged/uncommitted: `apps/web/next-env.d.ts`, `.codex/`.

### Work completed (D1.1–D1.7)

- D1.1: platform-seeded `UnitType` catalogue (11 codes, immutable codes,
  capability flags); `OrganizationalUnit` with tenant+organization ownership
  (immutable through the API — PATCH accepts only name/status), unique active
  code per organization, designated `legal_entity` root (`ROOT`) per
  organization that cannot be retired or moved, retire-never-delete.
- D1.2: `UnitPlacement` half-open `[valid_from, valid_to)` edges as sole
  hierarchy truth (ADR-033, no closure table). Moves are interval-preserving
  splits (backdated/future-dated safe, history retained). Cycle prevention:
  recursive-CTE subtree check re-run **after** acquiring a per-organization
  `pg_advisory_xact_lock` (service hardening added this session: Tier-2
  large-subtree (>25) reason requirement and root creation are also
  re-checked/serialized under that lock), plus a PostgreSQL
  `BEFORE INSERT/UPDATE` cycle-trigger as defence in depth. Traversal via
  recursive CTE on PostgreSQL, ORM walk elsewhere.
- D1.3: typed `UnitRelationship` (supports/operates/serves/hosts/funded_by/
  administratively_attached_to/functional_for) with overlap rejection;
  proven by test not to affect the tree.
- D1.4: `Site.home_unit` (tenant/org consistency validated); single
  deterministic backfill in migration `organizations.0003` — seed types →
  create one root per organization (+placement) → create `site:<code>` unit
  per Site (+placement) → link `Site.home_unit` — `get_or_create` on natural
  keys (idempotent), reverse unlinks and removes only D1-created
  roots/site-units/types while preserving Site records. `seed_development`
  follows the same sequence. Existing Site API unchanged except serializing
  `home_unit_id`.
- D1.5: effective-dated `UnitAssignment` (member/manager/deputy/acting/
  functional/operational/project_member-reserved kinds; same user+unit+kind
  overlap rejected; one primary *member* assignment per user+organization at
  an instant; at most one manager — and one acting manager — per unit per
  instant, all checked under the org lock) and `ReportingLine`
  (solid/dotted, self-report rejected). Reporting lines are never read by
  authorization code (grep test + behavioral test). Assignments require an
  active organization membership for the target user.
- D1.6: permissions `organization.structure.read/.manage`,
  `organization.unit_assignment.read/.manage` (registry + migration
  `authorization.0005` granting system owner/admin; read-only system *member*
  role receives the `.read` codes). FORCE RLS + `mova_app` grants on all five
  new tables (`organizational_units`, `unit_placements`,
  `unit_relationships`, `unit_assignments`, `reporting_lines`); `UnitType`
  is SELECT-only for `mova_app`. Server-resolved context only — client
  tenant/organization/ownership values are never trusted. Audit
  before/after + transactional outbox per change, none for no-op PATCH.
  Endpoints: `GET organization/unit-types|units|structure/tree|unit-relationships|unit-assignments|reporting-lines|members`,
  `POST organization/units`, `PATCH organization/units/<id>`,
  `POST organization/units/<id>/move` (Tier-2 reason), assignment
  create/end, reporting-line create. **No delegation API added** (ADR-030
  gate preserved); no role/permission inheritance; no unit-level RLS.
- D1.7: `/organization/structure` page (same-origin proxy, session +
  CSRF client): as-of-date tree, unit create/edit/move, relationships list,
  assignments (create/end), reporting lines (create/list); permission-aware
  presentation only. Nav entry “Structure” gated by
  `organization.structure.read`.

### Commands executed and results (2026-12-14, local workspace)

```text
ruff check apps/api tests                         All checks passed
manage.py check                                    0 issues
manage.py makemigrations --check --dry-run         No changes detected
pytest tests/unit tests/integration -q             97 passed (SQLite defaults;
                                                   includes 25 new D1 tests)
RUN_RLS_INTEGRATION=1 pytest tests/security -q -rs 20 passed, 1 skipped
  (skipped = real-service concurrency test, which requires Django itself on
   PostgreSQL; run separately below)
TEST_DATABASE_URL=<local PG> pytest                1 passed —
  test_structure_d1_rls.py::test_service_concurrent_opposing_moves_on_postgresql
  (genuinely concurrent transactions through structure_service.move_unit:
   exactly one winner, loser rolled back, tree acyclic)
manage.py spectacular --validate                   exit 0 (schema generated)
npm run lint (apps/web)                            passed (after effect fix)
npm run typecheck                                  passed
npm run test                                       37 passed (7 files)
npm run build                                      passed (route /organization/structure)
PostgreSQL test-DB creation during the PG run also exercised every D1
migration (incl. RLS + cycle trigger DDL) from an empty database.
```

### Browser verification (real Chrome; executed, not inferred)

Chrome was driven with Playwright-core against the installed Google Chrome
(the CUA browser host reported unavailable in this session, so no claim is
made for it) against the production Next.js build on :3000 and the Django dev
server on :8000, with the pre-existing local PostgreSQL (started before this
session; left running). Servers started for this check were stopped afterwards.
Passed checks: admin login; seeded tree load (root + `site:HQ-01` unit);
unit create; unit rename; persistence after reload; move under a new parent;
duplicate-code validation error shown; unit assignment created; reporting
line created; read-only member viewer sees the tree with no management
controls and its unit-create POST is denied by the API with 403.
Genuine full-page screenshots: `docs/implementation/screenshots/structure-admin.png`,
`structure-after-create.png`, `structure-after-move.png`,
`structure-validation-error.png`, `structure-assignments.png`,
`structure-viewer-readonly.png`. A scratch read-only dev user and scratch
`BROWSER-*` units were used only in the local dev database.

### Remaining limitations / deferred (unchanged scope boundaries)

D2 generalised unit scopes/role inheritance, D3 approval authority and the
ADR-030 delegation redesign/API, D4 workflow, D5 module activation remain
planned. Temporal-overlap enforcement is the locked service check (ADR-033
refinement in the D1 plan; `btree_gist` exclusion constraints rejected for
D1 with rationale recorded there). `GET organization/units` bootstraps a
missing root via the locked `ensure_root_unit` (relevant only for
organizations created after the backfill migration; there is no
organization-create API yet). Not deployed or released.


## Increment 1.2-D2 - Unit Scopes + Role Administration (2026-12-14)

Implemented on branch feat/1.2-d2-unit-scopes-role-admin from baseline ea3dd7e (D1 PR #17 merged). D2.1 unit AccessScope with exactly-one-target constraint/unique/idempotent ensure_scope; D2.2 Tier-3 registry inheritance (sensitive none, non-sensitive read read, other manage; manage never grants distinct read codes) with ancestor/subtree evaluation and unit-aware anti-escalation; D2.3 versioned sensitive_boundary blocking inherited sensitive reach across boundary with audit path snapshots; D2.4 role/assignment administration + minimal GovernanceChange Tier-2 maker-checker (backend maker!=checker, 409 stale, immediate removals/revocations, system roles immutable, audit+outbox atomic); D2.5 read-only effective-access inspection tagging legacy_delegation grants (ADR-030, D3 owns redesign; no delegation API added/changed); D2.6 /authorization/roles UI + boundary proposal on structure page.

Commands executed and results (2026-12-14 local): ruff passed; manage.py check 0 issues; makemigrations --check no changes; migrate (migrator settings, local PG) applied organizations.0004-0005 + authorization.0006-0008; pytest tests/unit tests/integration -q = 121 passed; RUN_RLS_INTEGRATION=1 pytest tests/security -q = 28 passed 1 skipped (Django-on-PG concurrency variant requires TEST_DATABASE_URL; raw-psycopg concurrent governance tests included in the 28); npm lint/typecheck passed, npm test 41 passed, npm build passed (route /authorization/roles). Browser: real Chrome/CDP against production frontend build + Django dev backend; screenshots docs/implementation/screenshots/roles-*.png, effective-access.png, governance-*.png verified by inspection.

Known limitation: legacy delegation-derived grants remain in evaluation and are tagged legacy_delegation in effective-access output (ADR-030 -> D3). Not deployed/released.
Migration reversibility verified locally 2026-12-14: migrate organizations 0003 + authorization 0005 (unapply OK), then migrate to latest (reapply OK).


## Increment 1.2-D3.5 - Delegation Lifecycle APIs & Administration UI (2026-12-15)

Implemented on branch feat/1.2-d3.5-delegation-lifecycle from baseline 81e8606 (D3.4 PR #22 merged). Shared lifecycle service (authorization/delegation_service.py) for DelegationGrant create/accept/suspend/reactivate/revoke/withdraw/expire with row locks, expected_version 409s, and atomic audit+outbox. Lifecycle representation: coarse status + governance_change FK, governance_approved_by/at, suspended_by/at, revoked_by/at, status_reason (migration authorization/0011, no new tables, existing FORCE RLS covers new columns); derived lifecycle_state subdivides pending (awaiting acceptance/governance/both/effective/activation, governance rejected/cancelled/apply_failed). D3.3 ck_dgrant_pending_not_accepted replaced by ck_dgrant_active_requires_acceptance because accepted sensitive grants legitimately remain pending until Tier-2 approval; acceptance and governance approval never substitute for each other and one shared activation path revalidates source authority at activation. Sensitive subsets propose through the existing GovernanceChange queue (new delegation_grant change type; checker = direct authorization.delegation.manage, maker!=checker enforced by backend; approval verifies the material snapshot, not raw version). APIs: GET/POST /api/v1/delegation-grants (party-scoped list, tenant-wide only for direct managers), detail, accept, withdraw (recipient party actions), suspend/reactivate/revoke (direct manager actions). UI: /authorization/delegations (list, create flow with source-assignment permission subset and sensitive flags, accept/withdraw, suspend/reactivate/revoke with reason, detail incl. governance metadata). Legacy delegation untouched (no conversion/retirement); monitoring auto-activation, configurable expiry and ADR-031 caps remain deferred. Operator guide: docs/implementation/D3.5-DELEGATION-LIFECYCLE.md.

Commands executed and results (2026-12-15 local): ruff passed; manage.py check 0 issues; makemigrations --check no changes; authorization.0011 applied to local PG, unapplied and reapplied cleanly; pytest tests/unit tests/integration -q (SQLite) = 200 passed (incl. 29 new D3.5 lifecycle tests; 2 pre-existing D3.3/D3.4 tests updated to the superseding D3.5 constraint, same denial intent); RUN_RLS_INTEGRATION=1 TEST_DATABASE_URL=<local PG> pytest tests/security -q = 44 passed (incl. 3 new genuine PG concurrency tests: accept-vs-revoke, double-accept idempotency, double-approve exactly-one-applies; raw FORCE RLS suites for delegation_grants/audit green); npm run test = 45 passed (10 files, incl. 4 new delegations page tests), lint 0, typecheck 0, build passed (route /authorization/delegations). A PostgreSQL-only defect was caught and fixed during testing: select_for_update+select_related across nullable FKs (outer-join FOR UPDATE) - the lifecycle lock now locks the bare row then reloads relations.

Not deployed or released. No production data changed; local dev PostgreSQL migrated through authorization/0011.


## Increment 1.2-D3.6a - Legacy Inventory Hardening (2026-12-15)

Implemented on branch feat/1.2-d3.6a-inventory-hardening from baseline d2d831a (D3.5 PR #23 merged). Scope: inventory reliability only - no conversion, no evaluator change, no migrations, no production access. `legacy_inventory.classify_legacy_delegations(now, tenant_ids, batch_size)` now iterates tenants with transaction-local `tenant_context` passes (no-organization pass plus one per organization, required by the FORCE RLS policies on access_scopes/roles/role_assignments/organizational_units), verifies PostgreSQL `app.current_tenant`/`app.current_organization` settings per pass, and reports per-tenant coverage: verified-zero tenants are `ok/total 0`, inaccessible or failed tenants land in `failures` with `complete: false` (command exits non-zero) instead of a silent zero-record inventory; tenant enumeration under a non-BYPASSRLS role (e.g. mova_app, whose tenants policy hides all rows) is treated as an explicit coverage failure unless `--tenant-id` values are supplied. Records gained delegator/recipient membership IDs, legacy `updated_at`, source assignment status/version and role code/status, membership/organization/unit active-state evidence, expiry evidence, `conversion_blockers` (open_ended_expiry, window_exceeds_90_days, not_yet_effective) separate from classification, inactive-membership invalid_source reasons, and a deterministic SHA-256 fingerprint over the conversion-material fields (field list in the module docstring). Per-tenant organization/unit statuses and active organization memberships are precomputed (no per-record membership queries) and delegations stream in batches. Command gained `--tenant-id` (repeatable) and `--batch-size`, prints `SHA-256:` over the canonical JSON payload, and fails non-zero when incomplete. Operator guide updated (docs/implementation/D3.3-LEGACY-DELEGATION-INVENTORY.md), ADR-030 D3.6a note added, and an Internal Validation Track proposal recorded (docs/implementation/INTERNAL-VALIDATION-TRACK-PROPOSAL.md; proposal only, not built).

Commands executed and results (2026-12-15, implementer): existing D3.3 inventory tests 3 passed; new tests/integration/test_d3_6a_inventory_hardening.py (8 tests: multi-tenant enumeration + verified-zero tenant, tenant restriction/no cross-tenant leak, inaccessible-tenant incompleteness, expiry blockers + inactive membership evidence, fingerprint stability/sensitivity/repeatability, batched 60-record run, read-only guarantee, command export SHA-256 + incomplete exit) passed on SQLite; combined D3.3 + D3.6a integration files 20 passed in suite order (a pre-existing ordering sensitivity in test_d3_3 test_migration_reverses_and_reapplies errors only when the D3.6a file is forced to run first in the same invocation; each file passes alone and in filename order). PostgreSQL: tests/security/test_d3_6a_inventory_rls.py 4 passed against the local migrated database - raw FORCE RLS context checks plus the real management command executed in a subprocess as the restricted mova_app role (per-tenant isolation with --tenant-id, incomplete/non-zero without tenant ids, bogus tenant fails loud). Full SQLite suite, Ruff, Django checks and the independent FCC tester report are recorded in the PR/final report.

Independent FCC tester (qa-engineer subagent, separate report): full SQLite suite 208 passed, PostgreSQL RLS suite 4 passed, Ruff clean, D3.3 file 12 passed standalone - but its adversarial probe confirmed two defects, both fixed before commit: (D1, medium) a delegation whose source scope organization belongs to another tenant matched no per-organization pass and vanished from a `complete: true` report; inventory now reconciles the per-tenant fetched count against a tenant-scoped delegation count, runs a catch-all pass for unseen records (classified, typically invalid_source), and fails the tenant loud if coverage still cannot be proven - regression test added. (D2, low) `--batch-size 0` raised an unhandled ValueError traceback; the command now converts it to a clean CommandError - regression test added. Re-verified after the fixes: D3.6a integration file 10 passed (SQLite), PostgreSQL RLS suite 4 passed as mova_app, full SQLite suite green.

Not deployed or released. No production connection, inventory, conversion or revocation occurred; no migrations added (makemigrations check must stay clean).


## Increment 1.2-D3.6a.1 - PostgreSQL Catch-all Fix & Migration Policy Record (2026-12-15)

Implemented on branch feat/1.2-d3.6a1-catchall-fix from baseline 5da398b (D3.6a PR #24 merged). Defect: the D3.6a catch-all fetched unseen legacy delegations with select_related("from_assignment__…"); on the non-nullable FK that is an INNER JOIN, so under FORCE RLS in the tenant-only catch-all context a delegation whose source assignment is hidden (e.g. scope organization of another tenant) vanished from the result; reconciliation failed the tenant loud (safe) but without record-level classification/evidence. Fix (legacy_inventory.py only, plus tests/docs): the catch-all now fetches plain delegation rows with no join through the assignment; a probe of delegation.from_assignment falling with ObjectDoesNotExist classifies the record invalid_source / missing_source_assignment via new _classify_inaccessible_source() from visible plain fields only (nested source/role/scope/delegator fields null, permission_codes empty, plain from_assignment_id retained, deterministic fingerprint over the available plain fields; revoked/expired precedence mirrors _classify_one; expiry evidence preserved; never valid). Independent QA (DEFECT-QA361-1, adjacent variant: assignment visible but its role RLS-hidden) showed _classify_one could still crash the whole tenant on a nested DoesNotExist; both the per-organization pass and the catch-all accessible branch now guard _classify_one with ObjectDoesNotExist -> _classify_inaccessible_source. Reconciliation still fails loud whenever complete coverage genuinely cannot be established; no RLS bypass, owner role or cross-tenant exposure; inventory remains read-only. No migrations (makemigrations --check --dry-run: no changes).

The eight approved D3.6 product-owner migration decisions are recorded verbatim in ADR-030 (D3.6a.1 note) and summarized in docs/implementation/D3.3-LEGACY-DELEGATION-INVENTORY.md: (1) open-ended/>90-day windows manual revoke-and-recreate, no auto conversion/truncation/extension; (2) recipient acceptance mandatory for every converted grant; (3) sensitive grants need original-delegator maker confirmation + independent Tier-2 checker, operator cannot substitute, 30-day window then explicit revocation with recorded disposition; (4) unknown/platform codes: no conversion including no partial subset; (5) invalid/ambiguous: manual disposition within 30 days by an authorized tenant security/authorization administrator with direct delegation-management authority; (6) production inventory procedure approved (mova_app, per-tenant context, reconciliation, named operator + separate approver, verified backup/PITR, access-controlled export, SHA-256, signed counts) but execution still requires named personnel/prerequisites - recording authorizes neither production inventory nor conversion; (7) retain legacy table read-only after evaluator retirement, do not drop at initial retirement; (8) non-acceptance after 30 days: revoke legacy access and close pending grant, recreation only via new D3.5 request. ADR-030 remains NOT fully implemented.

Commands executed and results (2026-12-15, implementer): ruff check on both changed Python files passed; manage.py check 0 issues; makemigrations --check --dry-run no changes; SQLite pytest tests/integration/test_d3_6a_inventory_hardening.py 10 passed (SQLite functional evidence only, not PostgreSQL/RLS proof); PostgreSQL tests/security/test_d3_6a_inventory_rls.py as restricted mova_app under FORCE RLS 6 passed in 14.82s, including new test_catchall_cross_tenant_scope_classified_not_dropped and test_catchall_hidden_role_classified_not_dropped (real inventory command via subprocess; complete=true, anomalous records classified invalid_source exactly once, no cross-tenant ids in output, fingerprints repeatable, rows/DelegationGrant count unchanged read-only).

Independent FCC tester (qa-engineer subagent Kepler, separate no-edit report): specified foreign-scope scenario PASS via its own scratch probe (21/21 checks, rc=0, complete, invalid_source/missing_source_assignment, no cross-tenant exposure, repeatability, read-only); PG suite 5 passed pre-QA-fix (6 passed on re-verification, 14.68s) and SQLite D3.6a file 10 passed (labelled SQLite); policy-docs review PASS for all eight decisions with only minor wording notes (since clarified: plain from_assignment_id retained). It found DEFECT-QA361-1 (hidden-role variant crashed the tenant, records lost - fail-loud/safe direction), fixed as above and independently re-verified PASS (its hidden-role probe rc=0/complete with both records present). Unverified live (tester + implementer): pre-fix live reproduction (race lost; baseline+diff inspection), revoked/expired catch-all precedence and hidden scope/membership variants by code inspection (same guarded path), full repository suite (CI covers on PR).

Not deployed or released. No production connection, inventory, conversion, revocation or deployment occurred; no migrations added.


## Internal Validation v0.1 - Disposable Environment & Scenario Seeder (2026-12-15)

Implemented on branch feat/internal-validation-v0.1 from baseline 50642ee (D3.6a.1 PR #25 merged). Internal engineering/QA capability only - not a customer-facing module and not an AI-agent feature. Lifecycle management commands (validation_env up|reset|down|status) manage a dedicated disposable PostgreSQL database (default mova_validation, name must match ^mova_validation(?:_[a-z0-9]+)?$) with explicit MOVA_VALIDATION_ENV=1 marker, local-host allowlist, APP_ENV prod/production refusal, and a refusal when the base URL already targets the validation database. Creation uses MOVA_VALIDATION_ADMIN_DATABASE_URL or MIGRATION_DATABASE_URL; ownership transfers to the migrator role; migrations apply as schema owner (config.settings.migrate); mova_app receives ordinary DML grants on the fresh database with audit UPDATE/DELETE and writes on permissions/platform_admin_assignments/organization_unit_types revoked. No credentials are printed. The ordinary development database mova is never targeted.

Versioned scenario v1 (tests/validation/scenarios/v1.py, deterministic uuid5 identities, fictional @validation.local users) seeds two tenants: alpha (VALHQ/VALLAB active, VALOLD archived; root/division/department(sensitive_boundary)/team units; sites VHQ-01/VLAB-01) and beta (BETAHQ), with 13 demo users (admin/checker/delegator/recipient/reader/creator, LAB-only outsider, inactive membership, suspended/expired/revoked assignments, beta-admin/beta-member), system roles plus validation-reader/validation-creator, and tenant/organization/unit scope assignments - all through existing bootstrap/structure services inside tenant_context. The API scenario runner (tests/validation/scenarios/runner.py, validation_scenario command, refuses unless MOVA_VALIDATION_ENV=1 and a mova_validation* database) exercises real endpoints as mova_app and asserts persisted state and audit/outbox evidence: direct access, inherited access, denied out-of-scope, sensitive boundary, tenant isolation (incl. existence-hiding 404), governance maker-checker, standard and sensitive delegation lifecycle, suspend/reactivate/revoke, audit attribution, expired/invalid authorization, and privilege-escalation probes (delegated approve denied 403/404 with persisted assertion that no role was created). PostgreSQL security layer (tests/security/test_validation_rls.py, gated on RUN_VALIDATION_RLS=1 + VALIDATION_ADMIN/APP_DATABASE_URL for the disposable database, skipped otherwise and never faked) verifies no-context denial, FORCE RLS tenant isolation, organization-context restriction, cross-tenant insert rejection, and append-only audit under mova_app. AGENTS.md now makes the standard process explicit: Plan -> Build -> Implementer tests -> Independent FCC QA -> Defect resolution -> Independent re-verification -> Review -> Commit -> PR -> CI -> Merge, with a no-edit tester protocol. Operator documentation: docs/implementation/INTERNAL-VALIDATION.md.

Independent FCC QA (first pass, no-edit): lifecycle reset/migrations reached the expected seeded state (2 tenants/13 users) and the unsafe-up refusal worked, but the QA scenario run crashed at check 08 with an unhandled UniqueViolation (duplicate site code VDEL-01 -> HTTP 500 from sites.py bare Site.objects.create) on a non-fresh database, and the RLS/ruff gates were not executed in that aborted session; verdict FAIL. Defect resolution: POST /api/v1/sites now catches IntegrityError from the unique (tenant, organization, code) constraint within the tenant-context atomic block and returns HTTP 409 site_code_conflict with full rollback (no partial audit/outbox); regression test test_site_duplicate_code_returns_409_not_500 added (SQLite functional evidence only, not RLS proof). Independent re-verification (round 2, no-edit, own executed runs): reset exit 0; status exists=true/2 tenants/13 users; scenario 13/13 PASS exit 0 on a fresh database (check 08 delegated site create 201, check 12 delegated_approve=403 role_created=False, zero traceback/500 lines); second-run duplicate probe: no crash, delegated_site=409, scenario completed (rerun FAIL lines expected without reset); PostgreSQL RLS suite as mova_app 5 passed exit 0; verdict PASS for those steps (ruff/manage.py check were not executed by the tester; implementer evidence: ruff clean, manage.py check 0 issues, makemigrations --check no changes). Final implementer run after a diagnostic-detail improvement to check 11: reset exit 0, scenario 13/13 PASS exit 0, RLS 5 passed.

Not deployed or released. No production connection, production data, legacy-delegation conversion/revocation, or D3.6b migration work occurred; no migrations added. Browser/Playwright validation is deferred to the next increment.


## Internal Validation v0.1 - Disposable Environment & Scenario Seeder (2026-12-15)

Implemented on branch feat/internal-validation-v0.1 from baseline 50642ee (D3.6a.1 PR #25 merged). Internal-only QA capability (not a customer module, no AI-agent product feature): `validation_env up|reset|down|status` management commands manage a dedicated disposable PostgreSQL database (default `mova_validation`) and refuse to run without MOVA_VALIDATION_ENV=1, on non-local hosts, with APP_ENV=prod/production, or with any database name not matching mova_validation[_suffix] (never the dev database `mova`); credentials are never printed. `up` creates the database (optionally via MOVA_VALIDATION_ADMIN_DATABASE_URL when the migrator lacks CREATEDB, transferring ownership to the migrator), applies migrations as schema owner, mirrors the migration-managed mova_app table grants (with audit append-only and read-only catalogue exceptions), and seeds versioned scenario v1 (tests/validation/scenarios/v1.py: two fictional tenants, multiple organizations/units/sites, deterministic uuid5 identities, demo users/memberships in varied states, system + custom roles, tenant/organization/unit scopes, inherited and sensitive-boundary examples, suspended/expired/revoked assignments). `validation_scenario` runs an API-level runner (tests/validation/scenarios/runner.py) through the real middleware/auth stack as the restricted mova_app role: direct, inherited, denied-outside-scope, sensitive boundary, tenant isolation, governance maker-checker, standard delegation acceptance, sensitive delegation governance+acceptance, suspend/reactivate/revoke, audit/outbox attribution, expired/invalid authorization, and privilege-escalation denial. A separate raw-psycopg security layer (tests/security/test_validation_rls.py, gated on RUN_VALIDATION_RLS=1) verifies FORCE RLS tenant/organization isolation, cross-tenant insert rejection and audit append-only behaviour as mova_app. AGENTS.md now makes the standard process Plan - Build - Implementer tests - Independent FCC QA - Defect resolution - Independent re-verification - Review - Commit - PR - CI - Merge explicit. Guide: docs/implementation/INTERNAL-VALIDATION.md. No migrations added (makemigrations --check --dry-run: no changes); the ordinary dev database and production were never touched.

Commands executed and results (2026-12-15, implementer): ruff check + format-check on all new files passed; Django check 0 issues; makemigrations --check --dry-run no changes; validation_env up/reset against disposable mova_validation (migrations applied reproducibly, deterministic reseeding verified across resets); validation_scenario as mova_app 13/13 checks PASS; PostgreSQL tests/security/test_validation_rls.py as mova_app under FORCE RLS 5 passed; guard checks confirmed (no marker and DB name `mova` both refused, status reports 2 validation tenants / 13 users); SQLite regression suites (D3.5 lifecycle, D3.4 evaluator, D3.6a inventory, D2 authorization) 74 passed with the ungated RLS module correctly skipped; SQLite results are functional evidence only, never PostgreSQL/RLS proof.

Independent FCC tester (qa-engineer subagent, separate report): independently exercised the disposable environment lifecycle (up/reset/status/down-up and guard refusals), reseeded scenario v1, ran the API scenario as mova_app and the PostgreSQL FORCE RLS suite, and probed workflow edge cases beyond the runner. It found one genuine application defect: creating a site with a duplicate code returned HTTP 500 instead of a conflict. Fixed narrowly in the sites API (IntegrityError from the unique (tenant, organization, code) constraint now returns 409 site_code_conflict with the audit/outbox transaction rolled back; regression test test_site_duplicate_code_returns_409_not_500 added). Re-verified after the fix by the implementer: D1 integration file 26 passed (SQLite), full scenario 13/13 PASS and PostgreSQL RLS suite 5 passed on the final code.

Not deployed or released. No production connection, production inventory, legacy conversion/revocation, or D3.6b work occurred. Browser/Playwright validation remains a proposed next increment (see INTERNAL-VALIDATION-TRACK-PROPOSAL.md).


## Increment 1.2-D3.6b S0 - Approved Decision Record (2026-12-15)

Documentation only. Product-owner approved recommendations R1-R11 from the D3.6b planning review (atomic activation + legacy revocation, separate DelegationConversion provenance preserving the AuditEvent XOR constraint, sensitive-deadline outcome matrix, at-least-once notification with confirmed-dispatch clock) are recorded in ADR-030 as the "D3.6b S0 decision record", supplementing - not altering - the original eight D3.6 migration policy decisions, which remain verbatim and unchanged. Also recorded: approved technical direction (atomic activation/legacy revocation with canonical lock ordering, committed closure then HTTP 409, governance apply_failed termination, REPEATABLE READ single-snapshot-per-decision evaluator evaluation with no silent weaker fallback, advisory-locked dispatcher/sweep/report commands with persistent run evidence, bounded retries and dead-letter handling) and mandatory production prerequisites (six-hourly sweep during live cohorts, daily report-only otherwise, scheduler-failure and heartbeat monitoring, overdue/dead-letter alerting, deliberate missed-heartbeat drill). Named operator, separate approver, alert owner, email-provider ownership, scheduler/monitoring establishment, and the missed-heartbeat drill are all recorded as TBD production blockers. Exact-at-deadline revocation is explicitly not guaranteed; legacy authority can remain active until successful closure if the sweep is unavailable.

No code, schema, migration, API, command, UI or test changes; no D3.6a functionality altered; no production inventory or conversion; no validation-environment operation. S1-S6 remain unauthorized pending a separate approval. ADR-030 remains NOT fully implemented (controlled legacy conversion and evaluator retirement still outstanding).


## Increment 1.2-D3.6b S1 - Conversion Provenance, Preparation & Linkage (2026-12-16)

Implemented on branch feat/1.2-d3.6b-s1-conversion-provenance from baseline e47ac00 (PR #28 S0 decision record merged). Scope is S1 only: provenance preparation and linkage of legacy delegation records to pending DelegationGrant records. No activation of converted grants, no legacy revocation, no notification, no scheduler, no API/UI endpoints for conversion (service layer only), and no production operation of any kind.

New DelegationConversion model (delegation_conversions; migrations 0012 + 0013 FORCE RLS mirroring 0010, vendor-guarded for SQLite) records tenant, nullable organization, legacy delegation, nullable resulting grant, source assignment/scope copies, status (prepared/linked/aborted), classification and conversion_blockers from the D3.6a classifier, canonical fingerprint + payload, permission codes, prepared snapshot, preparer, optional re-preparation attestation metadata, linker, correlation id and version. Database constraints: partial uniques (one active prepared/linked row per legacy record and per resulting grant; multiple historical aborted rows allowed), status/grant pairing, fingerprint format, attestation completeness (attestor + timestamp + 64-hex snapshot SHA-256 all-or-nothing), attestor != preparer, linked pair. Attestation fields are evidence METADATA ONLY (attestor identity, timestamp, exact snapshot SHA-256 bound in the service); no cryptographic signature is produced or verified anywhere. The existing AuditEvent XOR attribution constraint is unchanged: conversion audit/outbox events are direct (NULL legacy/grant attribution) and reference the conversion row; provenance linkage lives on DelegationConversion itself.

conversion_service.prepare_conversion: direct-only authorization.delegation.manage (delegated authority excluded, Q2) via evaluate_authorization(include_delegation=False); explicit organization_id context for organization-bound records (probed inside that context under FORCE RLS and verified against the classified record scope organization; wrong organization fail-closes with no row); eligibility only valid / valid_requires_governance with empty blockers (unknown/platform codes block the whole record); caller fingerprint must equal the freshly classified fingerprint; R11 drift aborts the prior preparation (retained as aborted history) and requires attestation whose SHA-256 binds the exact re-prepared snapshot, by a different direct-manage holder. Canonical lock order (existing conversion -> legacy), savepoint handling of partial-unique races with idempotent re-read. link_grant: locks grant -> conversion -> legacy; PENDING grants only (ACTIVE/SUSPENDED fail closed to manual disposition in S1); R1 evidence requires created_by == delegator == delegator_membership.user plus exactly one creation AuditEvent with no attribution fields, else fail closed; sensitive grants verified against the actual GovernanceChange (type/target/maker; REJECTED/CANCELLED/APPLY_FAILED fail; PENDING requires null checker; APPROVED/APPLIED requires checker == governance_approved_by != maker); exact snapshot equality (delegator/recipient/memberships, source assignment, scope, organization, permission codes, effective window, acceptance_required) and fingerprint recomputed under lock; source authority revalidated. Activation hold: _activation_blocker returns awaiting_conversion_activation for linked grants, the single choke point consulted by every D3.5 activation path (accept service+API, governance approval, refresh, direct reactivate) - preventing union-of-authorities while legacy whole-bundle delegation remains active; atomic activation + legacy revocation is a later slice (S2). classify_one_legacy_delegation reuses the D3.6a batch classification/fingerprint logic (batch output unchanged) and adds fingerprint_payload for the single-record path.

Commands executed and results (2026-12-16, implementer): ruff check apps tests clean; manage.py check 0 issues; makemigrations --check --dry-run no changes; migration forward/reverse/forward verified on local PostgreSQL (0013 -> 0011 -> reapply); SQLite tests/integration/test_d3_6b_s1_conversion_provenance.py 26 passed; SQLite regression (D3.5 lifecycle + D3.4 evaluator + D3.6a inventory + D3.3 grant + S1) 100 passed; PostgreSQL tests/security 56 passed, 1 skipped (validation-env-gated), including raw mova_app FORCE RLS tests, genuine PG concurrency (concurrent prepare yields one active row; concurrent double-link idempotent), D3.5 concurrency, and org-bound prepare+link under SET ROLE mova_app where tenant-only prepare fail-closes existence-hidden with no row. SQLite results are functional evidence only, never PostgreSQL/RLS proof.

Independent FCC QA (qa-engineer subagent, no-edit, round 1): FAIL - F1 MAJOR: org-bound prepare/link could not work under the restricted mova_app role (tenant-only probes made org-bound rows invisible; masked in tests by the BYPASSRLS seed connection); F2 MEDIUM: mandated regression command errored (test_d3_3 migration-reversal fixture; reproduced identically on clean HEAD e47ac00 in a separate worktree - pre-existing transactional-flush seeding interaction, not S1-caused) and the reversal test still targeted migration 0010; F3 LOW: error wording said "signed" snapshot; F4 LOW: attestation completeness not enforced at DB level (hash could be empty). Defect resolution: explicit organization_id contexts in prepare/link with scope-organization equality verification; d33 fixture idempotently reseeds system UnitTypes and the reversal test now targets 0013; wording corrected to "attested"; ck_dconv_attestation_complete strengthened (64-hex hash required when attested; clean() all-three-parts; db_default sentinel handled). Round 2 independent re-verification (same no-edit agent, own executed runs incl. 10 fresh adversarial probes under SET ROLE mova_app): PASS - all four findings fixed, mandated regression command 74 passed with no error, PG suite 56 passed/1 skipped, no remaining defects. Unverified: validation-environment RLS suite (disposable DB not provisioned), org-bound activation-hold under mova_app specifically (proven on SQLite service+API and tenant-scope PG), API-level prepare/link (no endpoints in S1 scope by design).

Not committed, merged, deployed or released. No production connection, inventory, conversion, notification, revocation or deployment occurred; no scheduler activated. Production prerequisites from ADR-030 remain TBD blockers (named operator, separate approver, alert owner, email-provider ownership/evidence, sweep scheduling + heartbeat monitoring, PITR/backup verification, missed-heartbeat drill). S2-S6 remain subject to separate authorization.


## Increment 1.2-D3.6b S2 - Conversion Activation & Closure (2026-12-17)

Implemented locally on branch feat/1.2-d3.6b-s2-conversion-activation from main 1a62b77 (D3.6b S1 PR #29 merged). This is the approved S2 lifecycle slice only. No production operations.

### Implementation

- Schema: authorization migrations 0014-0017. 0014 adds COMPLETED/CLOSED conversion states, completion/closure evidence, blocker evidence and global DelegationGrant WITHDRAWN evidence. 0015 is the compatibility marker for the corrected 0014 schema. 0016 relaxes governance-approval, suspension and revocation actor/timestamp checks so SET_NULL actor deletion preserves timestamps. 0017 adds legacy-revocation actor/timestamp evidence and updates the PostgreSQL completed-row immutability trigger.
- Atomic activation: recipient acceptance or Tier-2 governance approval activates the pending grant, completes the linked conversion and revokes legacy authority under Grant -> Conversion -> Legacy locks; governance paths hold GovernanceChange first. All state, audit and outbox writes share one transaction.
- R7: an exact identical ACTIVE grant is linked and completed with completion_kind=link_existing_active; no duplicate grant and no fabricated grant-activation audit.
- Closure: global recipient WITHDRAWN; linked withdrawal closes the conversion while preserving active legacy authority. Administrative revocation and Tier-2 rejection close the conversion and revoke grant + legacy atomically. Governance cancellation preserves LINKED/PENDING + legacy ACTIVE. repropose_governance locks the prior GovernanceChange before the grant and retains the original delegator as maker.
- Expiry/governance: reads do not expire or close linked conversions. The service-only operator recovery path closes an expired linked conversion, marks the grant EXPIRED and revokes legacy authority. Governance application that encounters linked expiry settles APPLY_FAILED with closure in the same transaction.
- Read semantics: refresh_grant, detail lookup and list/detail API GET paths are side-effect free for linked and unlinked grants; no activation, expiry, revocation or closure occurs during reads.
- R11: post-link fingerprint drift is persisted as an activation blocker; the original prepared fingerprint is not replaced. Re-preparation after drift in terminal conversion history requires a distinct direct-manage attestor and exact snapshot hash; the previous fingerprint remains in the historical conversion and the replacement outbox evidence.
- Presentation: global WITHDRAWN is shown and filterable in the existing delegation UI; the API schema exposes withdrawn_by_id and withdrawn_at. No conversion activation controls or conversion API/CLI were added. No scheduler, notification dispatch, 30-day deadline sweep/reporting, or S3 evaluator snapshot work was included.

### Verification executed (2026-12-17, implementer)

- Complete SQLite suite: 248 passed, 27 skipped. SQLite is functional evidence only, not PostgreSQL/RLS proof.
- PostgreSQL D3.6b security suite: 14 passed against a disposable PostgreSQL test database. Coverage includes FORCE RLS service activation/read as mova_app, concurrent prepare/link and accept-vs-revoke, linked expiry/read-only refresh, governance cancellation/re-proposal/rejection/APPLY_FAILED, actor SET_NULL deletion with timestamp/audit preservation, completion audit/outbox deduplication, and completed-row trigger enforcement.
- Frontend: 45 tests passed; ESLint and TypeScript passed.
- Ruff clean; Django system check 0 issues; makemigrations --check --dry-run reported no changes; OpenAPI validation 0 errors / 1 existing operationId warning; Docker Compose config and git diff --check passed.
- Migrations 0014-0016 were applied to the local development PostgreSQL database at initial verification; migration 0017 was subsequently applied during fresh re-verification after confirming zero existing conversion rows. The PostgreSQL test database was reused with `--reuse-db`. No production database or data was accessed.

### Remaining gate and release state

This historical entry is superseded by the independent S2 review closeout recorded below: scoped code review approved PR preparation with no critical/high-severity implementation defect found. Work remains uncommitted and unpushed; no PR, merge, deployment, production conversion, notification dispatch or scheduler activation has occurred. R2/R4/R8/R9 remain deferred/not verified; S3-S6 and production prerequisites remain outside this slice.


### Fresh re-verification addendum (2026-12-17, implementer)

- Complete SQLite suite: **249 passed, 27 skipped** (PostgreSQL/validation-environment gates); SQLite is functional evidence only.
- PostgreSQL D3.6b security suite: **14 passed** with the existing test database and --reuse-db; no database drop/recreation.
- Frontend: **45 passed**; ESLint, TypeScript and Next.js production build passed. Ruff, Django system check, migration-drift check and git diff --check passed.
- OpenAPI validation: 0 errors, 1 duplicate operation-ID warning for delegation-grant list/detail GET routes.
- Local development PostgreSQL migration 0017_conversion_legacy_revocation_evidence was initially pending. Existing conversion count was zero; migration applied successfully; authorization migrations 0001-0017 then showed applied and migrate --check passed.
- This was implementer re-verification, not independent FCC QA. No commit, push, PR, merge, deployment, production conversion, notification dispatch or scheduler activation.


## Independent S2 review closeout (2026-12-17)

- Decision: **APPROVED FOR SCOPED PR PREPARATION**. This is not approval of full ADR-030 completion, production readiness, commit, push, PR creation, merge or deployment.
- Review: local implementation, migrations, API/UI changes, tests, ADR-030 and roadmap inspected. No critical/high-severity implementation defect identified in the S2 scope.
- Evidence distinction: implementer verification recorded 249 backend tests passed / 27 skipped, a separate disposable-PostgreSQL D3.6b security run of 14 passed, 45 frontend tests passed, and lint/typecheck/build/Ruff/Django/migration-drift/diff checks passed. FCC did not independently execute the PostgreSQL or frontend suites in its own environment; its PostgreSQL test run skipped the 14 gated tests. Those passes remain implementer evidence, not FCC-run results.
- Requirement disposition: R1 PASS; R2 DEFERRED / NOT VERIFIED; R3 PASS; R4 DEFERRED / NOT VERIFIED; R5 PASS; R6 PASS; R7 PASS; R8 DEFERRED / NOT VERIFIED; R9 DEFERRED / NOT VERIFIED; R10 PASS for the implemented no-extension rule only; R11 PASS.
- Deferred scope: no executable deadline closure for activation-blocked records (R2), 30-day disposition tracking (R4), confirmed notification dispatch clock start (R8), or UTC 720-hour half-open deadline enforcement (R9) was implemented or verified in S2. These remain later D3.6b work.
- No production conversion, notification dispatch, deadline sweep, scheduler activation, production data access or deployment occurred.
- Release gate: deliberate S2-only staging and staged-diff review may proceed; commit/push/PR require separate explicit owner approval. Protected CI must pass, including PostgreSQL RLS/concurrency and frontend jobs, before any merge; merge requires separate explicit owner approval.


## 2026-12-19 — Main baseline and documentation refresh

D3.6b S2 is included in main through PR #30 (merge commit ae06dbc). The current main baseline is d6025ea. The S2 merge does not complete the full D3.6b scope: R2, R4, R8 and R9 remain deferred/not verified, and later D3.6b work remains outside this baseline.

The D4 worktree remains on feat/1.2-d4-workflow-definitions at base d6025ea. The separate MOVA checkout containing uncommitted D3.6b work was not accessed or changed. D4.0 discovery and design are complete; D4.1 has not started.

Documentation was refreshed in the D4 worktree: the root README now explains the product, current implementation, architecture, evidence and development setup in first-person project language; PROJECT_STATUS and ROADMAP distinguish merged work from the separate D3.6b checkout and the unstarted D4.1 slice; the documentation and architecture indexes identify the current sources; the D4 plan, scope decisions, implementation map and build tasks now use consistent terminology and reflect the agreed resolver, governance, effective-date, withdrawal and simulation boundaries; CHANGELOG reflects the merged baseline. Accepted ADRs and Architecture v2.1 were not changed. Historical implementation entries were retained.

This was a documentation-only change. No application code, migrations or tests were changed or run. Git status was checked: the tracked changes are documentation files and the five D4 planning/task documents remain untracked for review. No commit, push, PR, merge or deployment was performed as part of this refresh.


## 2026-12-20 — D4.1 workflow persistence and lifecycle foundation (local, uncommitted)

Implemented D4.1 only in the isolated D4 worktree on branch `feat/1.2-d4-workflow-definitions` (base `d6025ea`). No API endpoints, URLs, schema validation, simulation, governance extension, resolver, execution records or UI were added. No unrelated behaviour was changed.

### Changes

- Added `platform_core.workflow` and registered it in `config/settings/base.py` (no URL additions).
- Added `WorkflowDefinition` with immutable tenant/organisation ownership, stable `code`/`domain`/`transaction_type` matcher, `name`/`description`, `status` (`active`/`archived`), optimistic `version` and timestamps. Constraints: unique code per `(tenant, organization)`, positive version, valid status choices.
- Added `WorkflowVersion` with immutable tenant/organisation/definition ownership, `sequence`, JSON object `configuration`, lifecycle `status` (`draft`, `validated`, `published`, `active`, `retired`), publication/activation/retirement actor and timestamp evidence, optimistic `version` and timestamps. Constraints: unique sequence per definition, partial unique index allowing at most one `active` version per definition, positive sequence/version, lifecycle timestamp consistency, activation-requires-publication and actor/timestamp consistency. Model `clean()` validates cross-tenant/cross-organisation ownership and object-shaped configuration.
- Added model save/delete guards for ownership immutability, lifecycle transition order, published content/publication evidence immutability, one-way activation/retirement evidence and terminal retired versions (including no delete for published/active/retired rows).
- Added workflow migrations:
  - `0001_initial.py`: models, indexes and database constraints.
  - `0002_rls_policies.py` (PostgreSQL-only): `ENABLE` + `FORCE ROW LEVEL SECURITY` on both tables with strict tenant and organisation context (`mova_current_tenant()` and `mova_current_organization()`), matching `USING`/`WITH CHECK`, plus guarded `mova_app` table grants. Missing context fails closed.
  - `0003_lifecycle_guards.py` (PostgreSQL-only): triggers for immutable definition ownership, immutable version ownership, published content/evidence immutability, retired terminality/non-reactivation, lifecycle transitions and deletion protection; actor FKs remain nullable for `ON DELETE SET NULL` while timestamps persist.
- Registered only `workflow.definition.read` (module `workflow`, non-sensitive, organisation-required, inherited classification `read`) and `workflow.definition.manage` (module `workflow`, sensitive, organisation-required, inheritance `none`). Added matching action-code constants only; authorization evaluator semantics were unchanged.
- Added `authorization/0018_seed_workflow_definition_permissions.py`, idempotently seeding both permissions and granting them only to existing system owner/admin roles.
- Added focused SQLite tests in `tests/integration/test_d4_1_workflow_persistence.py` covering model fields, ownership validation/immutability, code and sequence uniqueness, active-version uniqueness, metadata constraints, lifecycle transitions, publication/activation/retirement metadata immutability, retired non-reactivation, deletion protection, permission registry/seed and migration idempotency.
- Added `tests/security/test_d4_1_workflow_rls.py` (gated by `RUN_RLS_INTEGRATION=1` plus `DATABASE_URL`/`MIGRATION_DATABASE_URL`) with raw PostgreSQL checks for FORCE RLS, missing-context fail-closed behaviour, `WITH CHECK`, definition/version triggers, active-version uniqueness and concurrent activation.

### Verification executed (implementer)

- `uv run python -m pytest tests/integration/test_d4_1_workflow_persistence.py -q` — **16 passed** (SQLite in-memory test database).
- `uv run python -m pytest tests/unit tests/integration -q` — **265 passed** (SQLite functional evidence only).
- `uv run python -m pytest tests/security -q` — **28 skipped**, including `tests/security/test_d4_1_workflow_rls.py`; no PostgreSQL security test ran in this environment.
- `uv run python -m ruff check apps/api tests` — All checks passed.
- `uv run python apps/api/manage.py check` — System check identified no issues (0 silenced).
- `uv run python apps/api/manage.py makemigrations --check --dry-run` — No changes detected.

### PostgreSQL validation limitation

PostgreSQL runtime validation was **not** executed. `docker version` could not connect to `npipe:////./pipe/dockerDesktopLinuxEngine` (daemon unavailable), no `.env` exists in the worktree, `DATABASE_URL` and `MIGRATION_DATABASE_URL` are unset, and `manage.py validation_env status` failed with `CommandError: MIGRATION_DATABASE_URL (or MOVA_VALIDATION_ADMIN_DATABASE_URL) is required.` Therefore the PostgreSQL-only RLS/trigger migrations and the gated raw-role test module remain unexecuted and unverified against PostgreSQL; SQLite passes are not RLS, trigger or concurrency evidence. Independent FCC QA was not spawned under the task instruction that the implementer must not delegate; results above are implementer-run only.

### Git and release state

All D4.1 changes remain uncommitted in `C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions`. The separate D3.6b checkout was not modified. No commit, push, PR, merge, deployment, production/database provider operation or independent QA run was performed.


### Documentation delivery addendum (2026-12-20)

The D4.1 documentation was expanded to follow the documentation structure and evidence discipline used in the completed OpsPilot delivery. The aim is to make the product and engineering work easier to assess and maintain without turning the writing into generic corporate language.

Updated the root README and documentation home; expanded the architecture overview to distinguish current Platform Core implementation from the target architecture; expanded tenant-isolation guidance to describe the D4.1 RLS and lifecycle controls with the outstanding PostgreSQL verification boundary; and expanded the testing strategy with the exact D4.1 evidence and required PostgreSQL follow-up. Added an operations documentation landing page and a D4.1 persistence/lifecycle technical note covering the models, constraints, triggers, permissions, migrations, scope exclusions and verification evidence.

The D4.1 implementation itself was not changed during this documentation pass. The accepted architecture and ADRs were not rewritten. Existing Project Status, Roadmap and implementation history remain the source for current delivery position and dated evidence. The D4.1 technical note records that the partial unique constraint enforces at most one active version per definition; it does not require every definition to have an active version before publication.

This documentation pass does not change the D4.1 verification status: PostgreSQL RLS, trigger and concurrency behaviour remain unverified in the current environment. No new tests were run as part of the documentation pass. No commit, push, PR, merge or deployment was performed.


## 2026-12-20 - D4.1 PostgreSQL gate and D4.2 typed workflow schema and validation (local, uncommitted)

This entry supersedes the earlier D4.1 statement that PostgreSQL runtime verification remained outstanding. Both D4.1 and D4.2 changes remain uncommitted in the isolated D4 worktree `C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions` on `feat/1.2-d4-workflow-definitions` (base `d6025ea`). The separate D3.6b checkout was not accessed or modified. No commit, push, PR, merge, deployment, production access or Docker volume/local-data reset occurred.

### D4.1 PostgreSQL gate

- Corrected `workflow/0003_lifecycle_guards.py` to use psycopg-compatible doubled percent placeholders in the lifecycle-transition trigger error message; the migration previously failed only on PostgreSQL.
- Used the existing disposable PostgreSQL validation database `mova_validation_d41` with migration applied by the migrator role and runtime checks executed by the restricted `mova_app` role through raw psycopg. Docker Desktop's existing `mova-db-1` container and its data volume were not reset or recreated.
- `uv run python -m pytest tests/security/test_d4_1_workflow_rls.py -q` with `RUN_RLS_INTEGRATION=1`, `DATABASE_URL` as `mova_app` and `MIGRATION_DATABASE_URL` as migrator: **7 passed** after the trigger fix. Coverage: FORCE RLS flags, tenant/organization visibility and missing-context fail-closed behaviour, `WITH CHECK` cross-tenant/cross-organization insert denial, definition code and active-version uniqueness, ownership trigger, published immutability/retired non-reactivation/deletion triggers and concurrent activation exactly one winner. The disposable migration was also rolled back and reapplied at the D4.1 gate.

### D4.2 implementation

- Added `apps/api/platform_core/workflow/validation.py`: deterministic, side-effect-free validator and `ValidationResult`/`ValidationIssue` contract for schema version 1. Covers document/stage/group strict fields, ordered stages, parallel approval groups and explicit quorum rules with bounds/contradictions, typed supported resolvers (`unit_manager` with boolean ancestor fallback, `requester_manager`, non-monetary `role_holder`, `functional_lead`), deferred rejection of `authority_holder`/`budget_holder`, unknown-field/type rejection, stable identifiers and duplicate rejection, typed namespaced condition operands/operators/values with composite depth/branch/node limits, explicit backward-only `return_to_stage_id` reference validation, resubmission rules, declared SLA ordering/bounds and policy flags, plus 64 KiB/depth/node/serialization limits. It performs no DB/resolver calls and creates no records or side effects.
- Added `apps/api/platform_core/workflow/migrations/0004_workflow_schema_version.py`: nullable derived `WorkflowVersion.schema_version` storage column, backfill from existing JSON configuration where a positive integer `schema_version` exists, `ck_wfversion_schema_version_positive` and `ck_wfversion_validated_requires_schema_version` constraints, and PostgreSQL trigger `trg_wfversion_schema_version_immutable` blocking schema-version changes after publication/activation/retirement. Existing D4.1 FORCE RLS and lifecycle/ownership triggers remain unchanged.
- Updated `apps/api/platform_core/workflow/models.py`: `schema_version` field synced from `configuration` on save/clean with direct-change rejection; `clean()` and `save()` reject invalid configurations for `validated`, `published` and `active` statuses before any write; published/active immutability includes the stored schema version; drafts may hold invalid configuration for editing. Validation failure raises Django `ValidationError` containing stable issue paths, codes and messages. No RLS, lifecycle, permission or active-version uniqueness semantics were weakened.
- Added `tests/integration/test_d4_2_workflow_validation.py`: 18 focused tests covering valid minimal/sequential/parallel configurations, quorum boundaries/contradictions/capacity, every supported and deferred/unsupported resolver, valid/invalid typed guards, unknown/missing fields and types, identifiers/duplicates, references/outcomes/resubmission/SLA/policy, configuration limits, deterministic errors and input immutability, schema-version persistence/constraints, invalid-to-validated blocking, lifecycle immutability, side-effect-free/no-query validation and tenant/organization ownership separation on SQLite.
- Added `tests/security/test_d4_2_workflow_schema_constraints.py`: gated PostgreSQL raw-`mova_app` tests for schema-version column presence and RLS isolation, positive/required schema-version constraints for validated versions, and schema-version immutability after publication/activation/retirement.
- Updated D4.1 test fixtures to a valid minimal configuration and updated D4.1 PostgreSQL seed SQL for the explicit schema-version column.

### Verification executed (implementer, 20 December 2026)

- `uv run python -m pytest tests/integration/test_d4_1_workflow_persistence.py tests/integration/test_d4_2_workflow_validation.py -q` (SQLite in-memory): **34 passed** (16 D4.1 + 18 D4.2 focused tests).
- `uv run python -m pytest tests/unit tests/integration -q` (SQLite functional evidence only): **283 passed**.
- `uv run python -m pytest tests/security -q` (default SQLite settings, gated PostgreSQL tests skipped): **29 skipped**; no PostgreSQL security test ran in that invocation. Skipped tests are not counted as passes.
- `uv run python -m ruff check apps/api tests`: **All checks passed**.
- `uv run python apps/api/manage.py check`: **System check identified no issues (0 silenced)**.
- `uv run python apps/api/manage.py makemigrations --check --dry-run`: **No changes detected**.
- Disposable PostgreSQL `mova_validation_d41`, `DJANGO_SETTINGS_MODULE=config.settings.migrate`, `uv run python apps/api/manage.py migrate workflow`: **workflow.0004_workflow_schema_version applied OK**.
- Disposable PostgreSQL rollback/reapply: `migrate workflow 0003` then `migrate workflow 0004` both **OK**, confirming migration reversibility.
- Disposable PostgreSQL security suite with `RUN_RLS_INTEGRATION=1`, `DATABASE_URL` as restricted `mova_app`, `MIGRATION_DATABASE_URL` as migrator: `uv run python -m pytest tests/security/test_d4_1_workflow_rls.py tests/security/test_d4_2_workflow_schema_constraints.py -q`: **10 passed** (7 D4.1 + 3 D4.2), including after rollback/reapply; **10 passed**.

### Documentation and boundaries

- Added `docs/implementation/D4.2-TYPED-SCHEMA-AND-VALIDATION.md`; updated D4.1 note, `PROJECT_STATUS.md`, `docs/implementation/ROADMAP.md` and related current-status overview/security/testing documentation with actual evidence. No accepted ADR or Architecture v2.1 decision was changed; no new permission, API, API route, frontend, simulation, governance publication/activation, workflow execution, task/inbox, timer/reminder/escalation worker, notification or domain transaction code was added.
- Independent FCC QA and independent re-verification were **not performed**; results are implementer-run evidence only. D4.3–D4.6 remain planned. All D4.1/D4.2 changes remain uncommitted.


## 2026-12-20 - D4.1/D4.2 persistence review corrections (local, uncommitted)

A focused review after the initial D4.1/D4.2 verification identified creation-time gaps not covered by the original suite: model saves could accept inconsistent tenant/organization/definition ownership, versions could be inserted directly into later lifecycle states, and partial configuration saves could leave the derived schema-version column stale.

Corrections:
- Definition saves now validate organization-to-tenant ownership; version saves verify tenant, organization and parent-definition consistency.
- Workflow versions must be created as drafts without publication, activation or retirement evidence. Later state changes continue through the existing lifecycle transition rules.
- Configuration saves that use update_fields now persist the derived schema_version column alongside the configuration.
- Added PostgreSQL migration workflow.0005_insert_and_ownership_guards to enforce definition organization/tenant consistency and version parent/organization consistency on insert, and to reject non-draft version inserts. Existing applied migrations were not rewritten.
- Added regression tests for model-save bypasses, update_fields synchronization and PostgreSQL trigger enforcement using the migrator role so the checks do not depend on RLS.

The initial focused run exposed an over-broad call to model clean() during updates; this was removed to preserve the established draft-editing contract while retaining explicit ownership checks and the existing D4.2 validation gate. The corrected focused suite subsequently passed 41 tests. PostgreSQL migration 0005 applied successfully and the existing D4.1/D4.2 PostgreSQL security suite passed 10 tests before the additional trigger-specific assertions were added. Full regression and final PostgreSQL re-verification remain pending.


## 2026-12-20 - D4.1/D4.2 review correction verification closeout (local, uncommitted)

- Added model-level tenant/organization/definition consistency checks on workflow saves.
- Added draft-only creation rules with no lifecycle evidence, enforced by Django and PostgreSQL insert triggers in workflow migration 0005.
- Corrected partial configuration saves so update_fields including configuration also persist the derived schema_version.
- Added regression coverage for the reproduced model-save bypasses, schema-version synchronization and raw PostgreSQL insert-trigger enforcement.
- Focused D4.1/D4.2 integration tests: **41 passed**.
- Complete unit/integration suite: **290 passed**.
- PostgreSQL D4.1/D4.2 security suite: **11 passed** using the disposable mova_validation_d41 database, including the new trigger-specific tests.
- Migration workflow.0005_insert_and_ownership_guards applied successfully to that disposable database.
- Ruff, Django system check, makemigrations --check --dry-run and git diff --check passed.
- A fresh empty-database migration-chain run was attempted but could not be created: the configured validation migrator role does not have CREATEDB permission. No existing database or Docker volume was reset or modified for this attempt.
- Independent FCC QA remains outstanding. All changes remain local and uncommitted; no push, PR, merge or deployment occurred.


## 2026-12-20 — D4.3 deterministic workflow simulation (local, uncommitted)

Implemented D4.3 only in the isolated D4 worktree `C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions` on branch `feat/1.2-d4-workflow-definitions` (base `d6025ea`). D4.1/D4.2 work was preserved. The separate D3.6b checkout was not accessed or modified. No commit, push, PR, merge, release, deployment, production access or Docker volume/local-data reset occurred.

### Implementation

- Added `apps/api/platform_core/workflow/resolvers.py`: read-only resolver adapters for `unit_manager` (active manager → acting manager → deputy manager tiers on the transaction unit, optional effective-dated ancestor fallback via `placement_at(as_of)` with cycle-safe 1000-step bound), `requester_manager` (active solid reporting line only), non-monetary `role_holder` (active organisation role then tenant-wide role, active assignment/membership/effective window, tenant or matching-organisation scope) and `functional_lead` (active functional-lead unit assignment). Resolved approvers must be active users with active tenant and organisation memberships. Results are deterministic, sorted by user ID, contain minimal approver data and distinguish `resolved`, `no_match`, `ambiguous`, `insufficient_context`, `unsupported`, `invalid` and `not_evaluated`. Deferred `authority_holder`/`budget_holder` and unsupported resolvers are never substituted. Naive `as_of` is rejected.
- Added `apps/api/platform_core/workflow/simulation.py`: `SimulationInput`, `RequesterContext`, `TransactionContext`, `SimulationResult`, `StageResult`, `GroupResult`, `QuorumResult`, `ConditionResult` and `SimulationIssue` contracts plus `simulate_workflow`. Validation runs configuration first (zero database queries on invalid configuration), then scalar/type context checks, persisted tenant/organisation/definition/version/requester membership checks and snapshot consistency (schema version, version sequence, configuration and persisted schema version). Evaluation covers ordered stages, parallel approval groups, group/stage conditions with typed operands, `any`/`all`/`count`/`percentage` quorum, rejection and return-for-correction paths, return-to-stage/return-to-requester, resubmission limits/comment warnings, unknown decision/stage warnings and declarative SLA/policy passthrough. Output is structured, JSON-safe, field-addressed and stable-coded; unmentioned resolved approvers default to synthetic approve decisions reported separately from explicit decisions.
- Simulation is deterministic and read-only: no random IDs, wall-clock reads, network calls, instances, tasks, inbox records, assignments, business transactions, audit/governance records, outbox events, notifications, timers or jobs. It is tenant/organisation scoped and does not mutate input configuration.
- Added `tests/integration/test_d4_3_workflow_simulation.py` with 25 focused SQLite tests covering sequential workflows and determinism; SLA/policy passthrough; parallel group quorums and rejection precedence; approver quorum boundaries; stage/group conditions and skipped groups; composite guards/missing operands; rejection/return/resubmission exhaustion/requester return; `unit_manager` exact/ancestor/no-fallback/ambiguous/acting/deputy/ambiguous-ancestor cases; `requester_manager` no-match/ambiguity/dotted-line exclusion/effective dates; `role_holder` organisation and tenant roles, archived role, expired assignment, missing role and scope restrictions; `functional_lead`; deferred/unsupported resolvers; invalid configuration with zero queries/no writes; missing/invalid/mismatched context; tenant/organisation isolation; read-only side-effect absence and input immutability; result structure, warnings/errors and JSON serialization; unknown approvers; inactive/non-member approvers; invalid resolver definitions/type validation; composite condition precedence; group condition missing operand; and naive `as_of` rejection.
- Added `docs/implementation/D4.3-DETERMINISTIC-WORKFLOW-SIMULATION.md`; updated `PROJECT_STATUS.md`, `IMPLEMENTATION_LOG.md`, `docs/implementation/ROADMAP.md`, D4 planning/decision/map documents and current architecture/security/testing/overview documentation with D4.3 scope and actual evidence. No accepted ADR or Architecture v2.1 decision was changed.
- D4.3 adds no migration, schema change, permission, API endpoint, URL or frontend change.

### Verification executed (implementer, 20 December 2026)

- `uv run python -m pytest tests/integration/test_d4_3_workflow_simulation.py -q` (SQLite in-memory): **25 passed**.
- `uv run python -m pytest tests/integration/test_d4_1_workflow_persistence.py tests/integration/test_d4_2_workflow_validation.py tests/integration/test_d4_3_workflow_simulation.py -q` (SQLite): **66 passed** (41 D4.1/D4.2 + 25 D4.3).
- `uv run python -m pytest tests/unit tests/integration -q` (SQLite functional evidence only): **315 passed**.
- `uv run python -m ruff check apps/api tests`: **All checks passed**.
- `uv run python apps/api/manage.py check`: **System check identified no issues (0 silenced)**.
- `uv run python apps/api/manage.py makemigrations --check --dry-run`: **No changes detected**.
- `git diff --check`: no whitespace errors reported (CRLF normalization warnings only).
- Disposable PostgreSQL `mova_validation_d41`, `RUN_RLS_INTEGRATION=1`, `DATABASE_URL` as restricted `mova_app`, `MIGRATION_DATABASE_URL` as migrator: `uv run python -m pytest tests/security/test_d4_1_workflow_rls.py tests/security/test_d4_2_workflow_schema_constraints.py -q`: **11 passed** (existing D4.1/D4.2 raw-role RLS/constraint/trigger tests). D4.3 adds no schema/migration and its simulation tests ran on SQLite only; SQLite results are not PostgreSQL RLS evidence.

### Boundaries and outstanding items

- Independent FCC QA / independent re-verification was not performed; all results are implementer-run.
- Fresh empty-database migration-chain verification remains outstanding because the configured validation migrator role lacks `CREATEDB` permission; D4.3 adds no migration.
- D4.4–D4.6 (governance/API, operator UI, hardening) remain planned. Workflow execution, instances, tasks, inboxes, transaction snapshots, timers, SLA execution, reminders, escalation workers, notifications, GovernanceChange publication/activation and business transactions remain outside D4.3.
- All D4.1/D4.2/D4.3 changes remain local and uncommitted.


## 2026-12-20 — D4.4 workflow governance and API (local, uncommitted)

Implemented the D4.4 backend slice in the isolated worktree `C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions` on `feat/1.2-d4-workflow-definitions`. D4.1–D4.3 code was preserved. The separate D3.6b checkout was not modified. No commit, push, PR, merge, release, deployment, production access or Docker volume/local-data reset occurred.

### Implementation

- Extended `GovernanceChange.ChangeType` with `workflow_publish` and `workflow_activate`; added migration `authorization.0019_d4_workflow_governance` to record the expanded choices. Reused the existing GovernanceChange maker/checker and explicit-apply routes; no new permission codes or second governance mechanism were introduced.
- Added organisation-scoped DRF APIs for workflow definition list/create/detail/update, version list/create/detail/edit, validation, simulation, publication/activation proposals, retirement, active withdrawal and version/governance history. All reads require `workflow.definition.read`; mutations require direct `workflow.definition.manage` authority. Tenant and organisation context come from the authenticated request context, and every object lookup is scoped to that context.
- Definition/version writes use optimistic concurrency. A definition allows one open draft/validated version. New versions copy the active version, latest published version or latest retained version so a withdrawn workflow can be restored as a new draft.
- Publication and activation proposals require a reason, effective date, expected definition/version values and a server-run D4.3 simulation. Invalid, blocked or incomplete simulations cannot be proposed. The stored impact preview contains a sanitised stage/group/resolver summary and configuration/input hashes; it does not persist approver IDs or email addresses. The standalone simulation endpoint performs no writes.
- The existing maker/checker flow enforces maker/checker separation. Future-effective proposals remain approved but unapplied until an authorised user explicitly applies them after their effective date. Application locks the definition before the target version, checks both concurrency values and the expected active-version identity, then publishes or switches the active version transactionally. Replacing an active version retires the old version and activates the new version in the same transaction.
- Added Tier-1 retirement for draft/validated versions and explicit active-version withdrawal, each requiring direct management authority, an expected version and a reason. Both write audit/outbox evidence transactionally. A published but inactive version cannot be retired through this safety path. A retired version is terminal; restoration creates a new draft from the last retained configuration.
- Added `tests/integration/test_d4_4_workflow_api.py` with five focused SQLite API tests covering organisation scoping, read/manage permissions, maker/checker separation, future-effective approval/application, simulation evidence, active-version replacement, Tier-1 withdrawal, refusal to Tier-1-retire a published inactive version and restoration from retained configuration. Malformed simulation decisions are rejected as request validation errors.
- Added `docs/implementation/D4.4-GOVERNANCE-AND-API.md`; updated the D4 plan, Project Status and roadmap. No accepted ADR or Architecture v2.1 decision was changed. D4.5 frontend work has not started. No workflow runtime, task, inbox, timer, reminder, escalation, notification or domain transaction capability was added.

### Verification executed (implementer, 20 December 2026)

- `uv run python -m pytest tests/integration/test_d4_4_workflow_api.py -q` (SQLite in-memory): **5 passed** after the final D4.4 code changes.
- `uv run python -m pytest tests/unit tests/integration -q` (SQLite functional evidence only): **320 passed in 47.37s** after the final D4.4 lock-order, input-validation and timezone-validation changes.
- `uv run python -m ruff check apps/api tests`: **All checks passed**.
- `uv run python apps/api/manage.py check`: **No issues (0 silenced)**.
- `uv run python apps/api/manage.py makemigrations --check --dry-run`: **No changes detected** after creating `authorization.0019_d4_workflow_governance`.
- `uv run python apps/api/manage.py spectacular --validate --file NUL --settings=config.settings.test`: **0 errors, 1 existing warning** for the duplicate delegation-grants GET operation ID; no workflow API schema errors or operation-ID collisions remain.
- `git diff --check`: no whitespace errors; only existing CRLF normalization notices were reported.
- D4.4 PostgreSQL FORCE RLS, restricted-role API/service, migration-upgrade and concurrent-governance verification has **not** been run. The earlier 11-test D4.1/D4.2 PostgreSQL suite is not D4.4 evidence. No PostgreSQL migration `0019` application is claimed.

### Boundaries

- Independent FCC QA / independent re-verification has not been performed.
- D4.5 operator UI and D4.6 hardening remain. D4.4 backend implementation is locally verified but not ready for merge until PostgreSQL/RLS/concurrency verification, independent review and migration-chain closeout.
- All D4.1–D4.4 changes remain local and uncommitted. No external or production action was taken.


## 2026-12-20 — D4.5 operator interface (local, uncommitted)

Implemented the D4.5 Next.js operator interface in the isolated D4 worktree. The separate D3.6b checkout was not changed. No commit, push, PR, merge, release or deployment occurred.

### Implementation

- Added a permission-aware Workflows navigation item and the organisation-context page at `/workflows`.
- Added a typed same-origin frontend API client for workflow definitions, versions, validation, simulation, governance proposals, version history, retirement/withdrawal and governance queue actions.
- Added definition listing and creation; version selection; structured stage and approval-group editor; supported resolver and quorum controls; optional typed guard JSON; save and validation feedback; simulation using synthetic transaction attributes; governance proposal submission; impact-preview review; maker/checker queue actions; version history; and direct-authorised retirement/withdrawal controls.
- The editor does not offer unsupported authority/budget resolver types, executable expressions or workflow runtime features. Published/active versions are read-only. The backend remains the authority for permissions, organisation scope, maker-checker separation and effective dates.
- Governance queue results are filtered to the selected organisation. The exact input used for a displayed simulation is retained and submitted with the publication/activation proposal so the preview and proposal evidence use the same simulation context.
- Added `apps/web/app/workflows/page.test.tsx` with permission-denial, read/manage presentation and workflow editor rendering coverage.
- Added `docs/implementation/D4.5-OPERATOR-INTERFACE.md` and updated the D4 implementation plan, Project Status and roadmap.

### Verification executed (implementer, 20 December 2026)

- `npm run test -- --run` in `apps/web`: **48 passed across 11 files**.
- `npm run typecheck`: **passed**.
- `npm run lint`: **0 errors**; an unnecessary hook-dependency warning was addressed in the final adjustment. A final lint rerun is still required.
- Production build: the first attempt using a temporary junction to dependencies in the other checkout failed because Turbopack refused to resolve Next.js outside the D4 workspace root. The junction was removed and a lockfile-based `npm ci` was started inside the D4 worktree; it had not completed at the time of this log entry. No package manifest or lockfile change was intended. The production build remains unverified.
- Independent FCC QA has not been performed.

### Boundaries and remaining work

- D4.5 is implemented locally but not ready for merge until final lint/build verification and independent review.
- D4.6 remains for D4.4/D4.5 PostgreSQL RLS and restricted-role verification, migration-upgrade/fresh-chain testing, concurrency checks, independent review and closeout.
- All D4.1–D4.5 changes remain local and uncommitted. No production or external provider action was taken.


### D4.5 final frontend verification addendum — 20 December 2026

After provisioning dependencies inside the D4 worktree with `npm ci` (450 packages; lockfile unchanged), the final checks completed:

- `npm run lint`: **passed with no errors or warnings**.
- `npm run typecheck`: **passed**.
- `npm run test -- --run`: **48 passed across 11 files**.
- `npm run build`: **passed**; Next.js compiled, completed TypeScript checks, collected page data and finished the production build.

D4.5 remains local and uncommitted. D4.4/D4.5 PostgreSQL/RLS and restricted-role verification, migration-upgrade/concurrency checks, and independent FCC QA remain for D4.6.


## 2026-12-20 ? D4.6 hardening verification (local, uncommitted)

Continued D4.6 in the isolated D4 worktree `C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions` on `feat/1.2-d4-workflow-definitions`. The separate D3.6b checkout was not modified. No commit, push, PR, merge, release or deployment occurred.

### PostgreSQL and migration checks

- Created disposable database `mova_validation_d4hardening` on the existing local PostgreSQL container. Applied current migrations as migrator, provisioned the restricted runtime role for the validation harness and seeded validation fixtures. Ran the D4.1/D4.2 PostgreSQL security suite with `DATABASE_URL` as `mova_app` and `MIGRATION_DATABASE_URL` as migrator: **11 passed**. Coverage includes FORCE RLS, tenant/organisation isolation and missing-context fail-closed behaviour, cross-scope `WITH CHECK` denial, ownership/lifecycle/schema guards, uniqueness and concurrent activation with exactly one winner.
- Created separate disposable database `mova_validation_d4upgrade`. Applied the full migration chain from empty, rolled authorization back to pre-D4 migration `0017`, then reapplied `authorization.0018_seed_workflow_definition_permissions` and `authorization.0019_d4_workflow_governance`: **all operations passed**.
- Both validation databases were disposable and separate from the persistent development database. No Docker volume or local application data was reset.

### Regression and static checks

- `uv run pytest tests/unit tests/integration -q`: **320 passed in 57.37s** (SQLite functional regression; not PostgreSQL evidence).
- `uv run ruff check apps/api tests`: **passed**.
- `uv run python apps/api/manage.py check`: **0 issues**.
- `uv run python apps/api/manage.py makemigrations --check --dry-run`: **No changes detected**.
- The PostgreSQL suite includes a two-connection concurrent activation race. Exactly one activation succeeds and one active version remains.

### Remaining D4.6 work

- A dedicated PostgreSQL-backed run of the D4.4 HTTP API/governance test suite using the restricted runtime role remains open. The five focused D4.4 API tests and 320-test regression are SQLite evidence.
- Independent FCC no-edit review and independent re-verification remain open. Implementer-run tests are not described as independent QA.
- Browser-level end-to-end review remains open; the production build is not a browser journey test.
- No commit, push, PR, merge, deployment or production operation was performed. D4 changes remain local and uncommitted; the D3.6b checkout and persistent Docker volumes were preserved.
