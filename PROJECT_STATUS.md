# MOVA Project Status

**Stage:** Foundation 0.1 — implemented, verified and pushed
**Last updated:** 2026-12-05
**Authority:** `docs/architecture/MOVA_Enterprise_System_Architecture_v2.0.md`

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
- Backend tests: 12 passed (unit + integration); 7 passed (PostgreSQL RLS).
  Default SQLite run: 12 passed, 1 module skipped.
- Backend lint: `ruff` all checks passed.
- Frontend shell (Next.js 16.5.0, React 19.3.1, TypeScript 5.9.3,
  Tailwind 3.4.17): `npm run lint`, `npm run typecheck` and `npm run build`
  passed.
- HTTP smoke test: API `/health/live` and `/health/ready` returned 200; the
  production frontend build returned 200 and rendered the live API status.
- GitHub Actions CI workflow authored for backend + frontend.
- GitHub remote verified **private**, empty (`size: 0`) with default branch
  `main`; Git authentication verified via the stored credential.
- Initial commit `c6e6bd2f42441111d5717e9c0392401b2af4f2f4`, documentation
  commit `7aa1db70cd720d8461b04064a3cee4f0e4d04f01`, and security remediation
  commit `ae995ee47314ef36445cc42ec5dd8117731127a2` pushed to `origin/main`;
  remote refs matched local and no force-push was used.
- GitHub Actions CI run `47477146077` passed on `7aa1db7`; CI run
  `47477387128` passed on `ae995ee`. Backend (lint, migrations, tests, RLS) and
  frontend (lint, typecheck, build) jobs both succeeded.
- Dependabot remediation: the initial push reported 11 alerts (6 high, 5
  medium) in DRF `3.16.1` and pytest `8.4.2`; upgraded to DRF `3.18.3` and
  pytest `9.2.0`, reran all gates, and open Dependabot alerts reached 0.

## Implemented, not yet verified

- Production settings (`config.settings.prod`) pass system checks but were not
  deployed or exercised.
- Container images for API/web and production deployment configuration remain
  planned.

## Planned

- Phase 1 platform core (organization CMS, authorization engine, audit viewer).
- Full offline command envelopes, durable workers and synchronization.

## Blockers

1. **GitHub CLI:** `gh` is not authenticated. Git push authentication works via
   the stored credential manager; install/authenticate `gh` for PR and workflow
   operations.
2. **Source documents:** the Architecture `.docx` and the UTS Product Portfolio
   PDF are absent from the workspace; the Markdown architecture is the working
   authority.
3. **WSL Docker:** Docker Desktop WSL integration is not enabled for Ubuntu;
   Docker is used from PowerShell instead.

## Next approved action

After the initial push: confirm the first CI run, enable branch protection and
required checks on `main`, then begin Phase 1.
