# MOVA Project Status

**Stage:** Phase 1, Increment 1.2 Slice C merged to `main` via PR #13
(merge commit `0708b1b`, 2026-12-13) with all required remote CI checks
passing; post-merge closeout merged via PR #14 (8dea00c); Architecture v2.1 consolidation (ADR-028..036, module catalogue) in documentation PR - not deployed/released
**Last updated:** 2026-12-13
**Authority:** `docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md` (v2.0 preserved as historical baseline)

## Status legend

- **Implemented and verified** — executed successfully in this workspace.
- **Implemented, not yet verified** — code/config exists but was not exercised.
- **Planned** — approved scope, not yet built.
- **Blocked** — requires a decision, credential or external change.

## Implemented and verified

- Engineering governance and documentation structure (`AGENTS.md`, ADRs,
  roadmap, testing and security notes, operations commands).
- Backend dependency environment via uv (Django 5.2.20, DRF 3.18.3,
  psycopg 3.3.9, pytest 9.2.0, pytest-django 4.14.0, ruff 0.17.6).
- Django system check: no issues.
- CI-1 (branch `chore/ci-foundation`, commit `35daa84b3f7b3209f3e9317052de7c3e71505149`):
  Django `check` and `makemigrations --check --dry-run` added to CI with
  stable Backend/Frontend job names preserved; PostgreSQL 16 RLS tests remain
  mandatory; OpenAPI schema artifact (30-day retention), report-only coverage
  artifact (30-day, no blocking threshold), and Next.js build artifact (7-day)
  uploaded; advisory security workflow (pip-audit, npm audit, Gitleaks) on PRs
  and weekly schedule; weekly uv/npm Dependabot with minor/patch grouping; all
  actions pinned to immutable SHAs; local PowerShell/Bash checks aligned.
  Local verification: Django check, migration consistency, Ruff, OpenAPI
  validation, 45 unit/integration tests, 13 PostgreSQL RLS tests, frontend
  lint, typecheck, and production build all passed. Remote CI pending PR.
- Initial migrations for tenants, organizations, identity, audit and events.
- PostgreSQL 16 integration through Docker Compose.
- Separate `mova_migrator` (schema owner) and `mova_app` (runtime,
  `NOBYPASSRLS`) roles, plus idempotent provisioning.
- PostgreSQL row-level security on seven tenant-owned tables, with `FORCE ROW
  LEVEL SECURITY` and fail-closed policies. Verified in `pg_class`/`pg_policies`.
- Append-only `audit_events` for the runtime role (no UPDATE/DELETE grant).
- Tenant-context hardening: malformed `X-Tenant-ID` values are ignored and
  suspended tenants cannot be selected.
- Local seed command creating a tenant, organization, site, user and
  memberships.
- Backend tests: 42 passed (unit + integration); 13 passed (PostgreSQL RLS).
  Default SQLite run: 42 passed, 1 module skipped by design.
- Backend lint: `ruff` all checks passed.
- Frontend shell (Next.js 16.5.0, React 19.3.1, TypeScript 5.9.3,
  Tailwind 3.4.17): `npm run lint`, `npm run typecheck` and `npm run build`
  passed.
- HTTP smoke test: API `/health/live` and `/health/ready` returned 200; the
  production frontend build returned 200 and rendered the live API status.
- GitHub Actions CI workflow authored for backend + frontend.
- GitHub remote `Urodin-Tech-Systems/MOVA` with default branch `main`; it was
  empty (`size: 0`) before the initial push, and Git authentication is available
  via the stored credential. The Markdown architecture is the authoritative
  source. Repository visibility is currently **public by owner decision**
  (confirmed 2026-12-11; see IMPLEMENTATION_LOG.md). No secrets are tracked.
- Initial commit `c6e6bd2f42441111d5717e9c0392401b2af4f2f4`, documentation
  commit `7aa1db70cd720d8461b04064a3cee4f0e4d04f01`, and security remediation
  commit `ae995ee47314ef36445cc42ec5dd8117731127a2` pushed to `origin/main`;
  remote refs matched local and no force-push was used.
- GitHub Actions CI run `47477146077` passed on `7aa1db7`; CI run
  `47477387128` passed on `ae995ee`. Backend (lint, migrations, tests, RLS) and
  frontend (lint, typecheck, build) jobs both succeeded.
- GitHub Actions CI run `47543533405` passed on Increment 1.1 HEAD `7318053`
  (2026-12-05); dependency-graph update runs `47543537129` (2026-12-05) and
  `48066514470` (2026-12-08) also completed successfully on the same SHA.
  Baseline re-verified locally on 2026-12-11: Django check, migration-drift
  check, `ruff`, 42 unit/integration tests, 13 PostgreSQL RLS tests, OpenAPI
  schema validation, frontend lint and typecheck all passed.
- Dependabot remediation: the initial push reported 11 alerts (6 high, 5
  medium) in DRF `3.16.1` and pytest `8.4.2`; upgraded to DRF `3.18.3` and
  pytest `9.2.0`, reran all gates, and open Dependabot alerts reached 0.

## Phase 1, Increment 1.1 — implemented and verified locally and in remote CI

- Session authentication: `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`
  and `GET /api/v1/auth/session`; CSRF is required for login and logout and the
  session endpoint sets the CSRF cookie.
- Verified context resolution from identity and membership only: client tenant
  and organization selectors are matched against active memberships, malformed
  selectors are rejected or ignored as designed, and suspended tenants are
  excluded.
- Deny-by-default authorization engine with permission registry, tenant and
  organization roles, scoped assignments, expiring assignments, delegations and
  explicit platform-admin assignments. Django superuser status never bypasses
  API authorization.
- Role and assignment APIs enforce action permissions and block privilege
  escalation by requiring the actor to hold every permission being granted or
  added to an existing role.
- Organization-scoped role and assignment commands now establish the matching
  organization database context so PostgreSQL RLS policies allow the operation.
- PostgreSQL RLS added for `roles`, `access_scopes`, `role_permissions`,
  `role_assignments` and `delegations`; platform tables are read-only for the
  runtime role.
- Migrations `authorization.0001`–`0003`, `identity.0002` and `tenants.0003`
  apply cleanly from an empty PostgreSQL database.
- Seed command remains idempotent and now creates system roles and tenant and
  organization role assignments.
- OpenAPI schema generated by drf-spectacular validates with zero errors and
  zero warnings; schema validation is part of the aggregate check and CI.
- Verification: 42 unit/integration tests passed, 13 PostgreSQL RLS tests
  passed, `ruff` passed, schema validation passed, and migrations plus RLS were
  verified on a clean database.

- Increment 1.2 Slice B (PR #11, commit `63bd880`, merge commit `8426f1c`,
  2026-12-13): session provider with explicit loading/authenticated/
  anonymous/error states and classified failures; authentication route
  guard; application shell with permission-aware navigation and
  server-supplied tenant/organization selectors; authenticated dashboard;
  same-origin API access with no upstream URL exposure; login
  Content-Type fix with regression tests; Vitest frontend suite (19 tests)
  wired into CI. Local verification: frontend tests (19 passed), lint,
  typecheck, and production build passed; all required GitHub checks
  passed on PR #11 (Backend lint/migrations/tests/RLS; Frontend
  lint/typecheck/test/build). `apps/web/next-env.d.ts` local modification
  preserved unstaged (SHA256 `0F706298...`).
- Increment 1.2 Slice C — Organization Profile Management (merged:
  PR #13 https://github.com/Urodin-Tech-Systems/MOVA/pull/13, implementation
  commit `73a9e03`, merge commit `0708b1b579e05eb1a3c8ba6d57c073daef9b5092`,
  merged 2026-12-13T13:49:28Z after required CI passed): optional profile fields on
  the existing Organization model (type catalogue, registration number,
  contact, address, country/timezone/currency/locale, fiscal year start)
  via migration `organizations.0002`; `GET`/`PATCH
  /api/v1/organization/profile` resolved only from verified server-side
  context; new `organization.update` permission (migration
  `authorization.0004`, granted to system owner/admin roles only);
  audit before/after for changed fields only and transactional outbox
  event `organization.profile.updated` in the same transaction (no
  audit/event for no-op submissions); responsive `/organization`
  frontend page with permission-aware controls and navigation. Local
  verification: 72 backend unit/integration tests passed (27 new Slice C
  tests, including cross-org/cross-tenant denial, tampered-identifier,
  validation, no-op and rollback cases, and clearing validated fields),
  13 PostgreSQL RLS tests passed, frontend 29 tests + lint + typecheck +
  production build passed, Ruff/Django/migration-drift/OpenAPI checks
  passed, clean-database migration verified (FORCE RLS intact after
  restoring it with pending FK trigger events flushed via
  `SET CONSTRAINTS ALL IMMEDIATE`), and `authorization.0004`
  reverse/reapply verified. Remote CI on PR #13: Backend (lint,
  migrations, tests, RLS) and Frontend (lint, typecheck, build) passed
  on both push and PR runs; advisory Dependency audit and Secret scan
  also passed. Browser verification (post-merge closeout, local dev
  environment): login page, authenticated dashboard (showing
  `organization.update` among 14 context permissions), and the
  organization profile page were inspected running; demo profile values
  saved through the real form (success message, `PATCH` 200) and
  confirmed persisted by a subsequent `GET`. Genuine screenshots in
  `docs/implementation/screenshots/`. Not deployed or released.

## Implemented, not yet verified

- Production settings (`config.settings.prod`) pass system checks but were not
  deployed or exercised.
- Container images for API/web and production deployment configuration remain
  planned.

## Planned

- **Next implementation: Increment 1.2-D1 - Organisational Structure Foundation**
  (unit types/units/placements/relationships, UnitAssignment/ReportingLine,
  Site.home_unit backfill; ADR-028/033). Planned in the D1 hand-off from the
  v2.1 documentation task; **not started**.
- Phase 1 platform-core increments after D1: D2 unit scopes/role admin, D3
  approval authority + ADR-030 safe delegation (no delegation API before it),
  D4 workflow definitions, module entitlement/activation, audit viewer,
  documents, forms, notifications.
- Business modules per Architecture v2.1 / MODULE-CATALOGUE.md - all planned,
  none implemented: Projects & Grants, Procurement, Inventory, Finance,
  People/Leave, Timesheets & Effort Allocation, Payroll (future), Travel,
  Fleet, Assets, Governance/Performance.
- Full offline command envelopes, durable workers (ADR-020) and synchronization.

## Blockers

1. **GitHub CLI:** resolved — `gh` is authenticated (account
   `fortunembwana`, `repo`/`workflow` scopes) and was used for the Slice C
   push, PR #13 creation, CI watching and merge. Earlier entries recording
   `gh` as unauthenticated were accurate when made.

Resolved environment note: Docker Desktop WSL integration for Ubuntu remains
disabled, but Docker from PowerShell is verified working (Compose PostgreSQL
started and used for the 2026-12-11 RLS re-verification). This is no longer a
blocker; WSL remains a supporting environment only.

## Next approved action

Architecture v2.1 consolidation (this documentation change, based on verified
`main` `8dea00c`), ADR-028..036: no application code changed and **D1 was not
started**. Next approved action: implement **Increment 1.2-D1 -
Organisational Structure Foundation** from the approved D1 hand-off plan
(maintained with the v2.1 PR) under a separate BUILD task. (CI-1 follow-up
merged as PR #10, `15764f9`; Slice B merged as PR #11, `8426f1c`; Slice C
merged as PR #13, `0708b1b`; Slice C closeout PR #14, `8dea00c`.)
