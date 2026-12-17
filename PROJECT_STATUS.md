# MOVA Project Status

**Stage:** Phase 1, Increment 1.2-D3.6b S2 - implementation complete locally and approved for scoped PR preparation after independent review (2026-12-17). Implementer verification: 249 backend tests passed, 27 skipped; separate disposable-PostgreSQL security run: 14 passed; frontend: 45 passed; lint, typecheck, build, Ruff, Django check, migration-drift and diff checks passed. The independent FCC review did not execute the PostgreSQL or frontend suites itself; those results are implementer evidence. FCC reviewed the code and local test evidence and found no critical/high-severity implementation defect in the S2 scope.

D3.6b S1 merged via PR #29 (implementation 49d23a1, merge efd4c9a). S2 is on `feat/1.2-d3.6b-s2-conversion-activation`, based on main `1a62b77`. S2 is not committed, pushed, opened as a PR, merged, or released. R2, R4, R8 and R9 remain deferred/not verified; S3-S6 remain unstarted. Production prerequisites (named operator, separate approver, alert owner, email-provider ownership, scheduler/heartbeat monitoring, PITR verification, missed-heartbeat drill) remain TBD blockers. Earlier: D2 merged via PR #18; D1 via PR #17; Slice C via PR #13; Architecture v2.1 consolidation merged.

**Last updated:** 2026-12-17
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
- Increment 1.2-D1 - Organisational Structure Foundation (implemented and
  verified locally, 2026-12-14; D1.1-D1.7): platform-seeded unit types and
  organisational units with a designated `legal_entity` root per
  organization; effective-dated `UnitPlacement` hierarchy (half-open
  intervals, interval-preserving moves, recursive-CTE traversal, cycle
  prevention by service check under a per-organization PostgreSQL advisory
  transaction lock, a database cycle trigger as defence in depth, and
  Tier-2 reason required for large-subtree moves); typed non-structural
  `UnitRelationship`s that never affect containment; `Site.home_unit`
  with an idempotent, reversible backfill (seed types -> root units ->
  site units -> link); effective-dated `UnitAssignment` (one primary
  member assignment per user+organization, one manager per unit per
  instant) and `ReportingLine` (routing only - authorization code never
  reads it, enforced by test); new permissions
  `organization.structure.read/.manage` and
  `organization.unit_assignment.read/.manage` enforced server-side with
  tenant/organization isolation, PostgreSQL FORCE RLS on all five new
  tables, audit before/after and transactional outbox events (none for
  no-op updates); minimal `/organization/structure` frontend (tree with
  as-of date, unit create/edit/move, relationships, assignments and
  reporting lines) behind the established same-origin session/CSRF proxy.
  Local verification: 97 backend unit/integration tests passed (25 new
  D1 tests), 20 PostgreSQL RLS/security tests passed plus the real
  `move_unit` concurrent-opposing-moves service test passed on a
  PostgreSQL test database (exactly one winner, acyclic tree), Ruff,
  Django check, migration-drift check and OpenAPI validation passed,
  frontend 37 tests + lint + typecheck + production build passed.
  Browser verification in real Chrome against the running local app
  (production Next.js build + Django dev server): admin login, structure
  load, unit create/rename/move, duplicate-code validation error,
  persistence after reload, assignment and reporting-line creation, and
  a read-only member account seeing the tree with no management controls
  and its create attempt denied with HTTP 403 by the API. Genuine
  screenshots: `docs/implementation/screenshots/structure-*.png`.
  Explicitly not in D1: unit scopes/role inheritance (D2), approval
  authority and any delegation API (D3, ADR-030 gate), workflow (D4),
  module activation (D5), unit-level RLS.

## Implemented, not yet verified

- Production settings (`config.settings.prod`) pass system checks but were not
  deployed or exercised.
- Container images for API/web and production deployment configuration remain
  planned.

## Planned

- **Next action: owner review of the exact staged S2 change set.** Commit/push/PR
  require explicit owner approval; protected CI must pass before merge, and
  merge requires separate explicit owner approval. Deferred R2/R4/R8/R9 work
  must be planned as later D3.6b slices; no S3 implementation is included here.

- Phase 1 platform-core increments after D3.6b S2 QA closeout: remaining
  D3.6b slices, D4 workflow definitions, module entitlement/activation, audit viewer,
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

S2 has passed scoped code review and is approved for PR preparation, not for
full ADR-030 completion or production use. The next release steps are:
(1) owner review of the exact staged change set, (2) explicit owner approval
to commit and push/open the PR, (3) green protected CI including real
PostgreSQL RLS/concurrency and frontend jobs, and (4) explicit owner approval
to merge. No commit, push, PR, merge or deployment has been performed for S2.

## D3.6b requirement tracking after S2 review

| Requirement | Status | Tracking note |
|---|---|---|
| R1 | PASS | Delegator-created grant evidence retained. |
| R2 | DEFERRED / NOT VERIFIED | Deadline closure when activation remains blocked is not implemented in S2. |
| R3 | PASS | Tier-2 rejection closes conversion and revokes pending grant + legacy authority atomically. |
| R4 | DEFERRED / NOT VERIFIED | 30-day disposition tracking is not implemented in S2. |
| R5 | PASS | Future-effective legacy windows are preserved; no premature conversion. |
| R6 | PASS | Exact legacy effective window is preserved. |
| R7 | PASS | Identical ACTIVE grant is linked and completed without duplicate grant or fabricated activation audit. |
| R8 | DEFERRED / NOT VERIFIED | Confirmed notification dispatch as the clock-start event is not implemented in S2. |
| R9 | DEFERRED / NOT VERIFIED | UTC 720-hour deadline and half-open boundary are policy-only; no executable deadline implementation/tests in S2. |
| R10 | PASS (scoped) | Implemented no-extension rule; deadline lifecycle remains deferred. |
| R11 | PASS | Fingerprint drift blocks activation; re-preparation requires distinct approver attestation and preserves history. |

Do not use S2 as evidence that R2/R4/R8/R9 are operational. No production
conversion, notification dispatch, deadline sweep, scheduler activation or
deadline-driven revocation is authorized by this closeout.

## Increment 1.2-D2 — merged (PR #18) and verified

- D2.1 unit-scope `AccessScope` kind: exactly-one-target DB constraint,
  tenant/org/unit consistency, unique unit scope, idempotent
  `ensure_scope(unit)`, status validation; tenant/org/self unchanged.
- D2.2 Tier-3 inheritance in the permission registry (sensitive→`none`,
  non-sensitive read→`read`, other→`manage`; `manage` never grants distinct
  read codes); ancestor/subtree evaluation via D1 services; ReportingLine
  has no authorization effect.
- D2.3 versioned `sensitive_boundary` on organisational units blocking
  inherited sensitive reach across the boundary (exact/below-boundary and
  tenant/org access unchanged); boundary path snapshot in audit evidence.
- D2.4 organisation role/assignment administration with minimal Tier-2
  `GovernanceChange` maker-checker (backend-enforced maker≠checker,
  optimistic version → 409 on stale, impact preview, audit+outbox atomic);
  pure removals/revocations immediate; system roles immutable here.
- D2.5 read-only effective-access inspection with reason codes and source
  tagging (direct vs `legacy_delegation`, ADR-030 limitation deferred to D3).
- D2.6 `/authorization/roles` UI + boundary proposal on the structure page;
  real-Chrome browser verification with screenshots (see
  `docs/implementation/D2-UNIT-SCOPES-ROLE-ADMINISTRATION-PLAN.md`).
- Verification 2026-12-14: ruff/check/migration-drift passed; 121 backend
  unit/integration tests passed; 28 PostgreSQL RLS tests passed (1 skipped:
  Django-on-PG concurrency variant needs `TEST_DATABASE_URL`); frontend
  lint/typecheck passed, 41 tests passed, production build passed.
  Not deployed or released.

## Internal Validation v0.1 - implemented and merged (PR #26)

- Disposable validation environment lifecycle (`validation_env up|reset|down|status`)
  for the dedicated `mova_validation` PostgreSQL database with explicit-marker,
  name-pattern, local-host and production-refusal guards; migrations run as
  schema owner and the restricted `mova_app` role receives least-privilege
  grants (audit remains append-only). The ordinary development database is
  never targeted.
- Versioned demo scenario v1: two tenants, multiple organizations/units/sites,
  13 fictional users across membership/assignment lifecycle states, system and
  custom roles with tenant/organization/unit scopes, seeded through existing
  bootstrap/structure services under tenant context.
- Real-API scenario runner (`validation_scenario`, as `mova_app`): 13 checks
  covering direct/inherited access, scope and sensitive-boundary denial,
  tenant isolation, governance maker-checker, standard and sensitive
  delegation lifecycle, audit/outbox attribution, expired/invalid
  authorization, and privilege-escalation probes with persisted-state
  assertions. PostgreSQL FORCE RLS security layer
  (`tests/security/test_validation_rls.py`, `mova_app`, gated and never faked).
- QA-found defect fixed: duplicate site code on POST /api/v1/sites now returns
  HTTP 409 `site_code_conflict` (full rollback) instead of an unhandled 500,
  with regression test. Independent FCC QA first pass verdict was FAIL on
  that defect. Independent re-verification (round 2): reset exit 0, status
  2 tenants/13 users, scenario 13/13 PASS exit 0, duplicate-site probe
  graceful 409 with no crash, PostgreSQL RLS 5/5 PASS as `mova_app`;
  verdict PASS for those steps (ruff/`manage.py check` not executed by the
  tester; implementer evidence: ruff clean, check 0 issues,
  migration-drift clean).
- `AGENTS.md` standard process made explicit (Plan -> Build -> Implementer
  tests -> Independent FCC QA -> Defect resolution -> Independent
  re-verification -> Review -> Commit -> PR -> CI -> Merge). Operator guide:
  `docs/implementation/INTERNAL-VALIDATION.md`. Browser/Playwright validation
  deferred to the next increment. Not deployed or released; no production
  systems or data touched; no migrations added.

## Increment 1.2-D3.6b S0 - decision record (2026-12-15)

- **Recorded:** product-owner approved D3.6b decisions R1-R11, technical
  direction, and production prerequisites in ADR-030 ("D3.6b S0 decision
  record"), supplementing the original eight D3.6 migration decisions
  unchanged. S1 was separately approved and merged via PR #29. S2 was
  separately approved, independently reviewed for scoped PR preparation,
  and remains unreleased; R2/R4/R8/R9 are deferred/not verified.

- **Blocked (production prerequisites, TBD):** named operator, separate
  approver, alert owner; email-provider ownership; automated sweep
  scheduling (six-hourly during live cohorts, daily report-only
  otherwise) with persistent run evidence; scheduler-failure and
  heartbeat monitoring with overdue/dead-letter alerting; deliberate
  missed-heartbeat drill. Exact-at-deadline revocation is not guaranteed.


## Increment 1.2-D3.6b S2 — implemented locally, verification passed (2026-12-17)

- Restored the tracked delegation_service.py from main after discovering
  that the local S2 attempt had truncated it to zero bytes. Existing untracked
  backups, scripts, logs and notification work were preserved.
- Added conversion completion/closure evidence and terminal states:
  COMPLETED, CLOSED, completed_by, completed_at, completion_kind,
  closed_by, closed_at, and blocker evidence. Actor foreign keys use
  SET_NULL; timestamps remain the durable evidence.
- Added atomic linked-conversion activation. Recipient acceptance or Tier-2
  governance approval can complete the conversion, activate the pending grant,
  and revoke legacy authority in one transaction.
- Implemented R7 exact-existing-active linkage with
  completion_kind=link_existing_active; it links and completes without
  creating a duplicate grant or a fabricated activation audit event.
- Implemented global recipient WITHDRAWN state. Withdrawal of a linked
  pending grant closes the conversion but preserves active legacy authority.
  Administrative revocation and Tier-2 rejection close the linked conversion,
  revoke the grant, and revoke legacy authority atomically.
- Governance cancellation preserves the linked/PENDING grant and active
  legacy authority. repropose_governance and activate_conversion are
  service recovery primitives only; no conversion API, operator UI, CLI,
  scheduler or production execution was added. Governance expiry during
  application settles APPLY_FAILED with conversion closure in the same
  transaction.
- Reads/refresh are side-effect free for all grants/conversions: they do not
  activate, expire, revoke or close records. Explicit lifecycle actions and
  the internal operator conversion recovery path perform writes. Linked
  expiry remains unchanged on read and closes only on explicit operator action.
  Completed conversion rows are immutable at model level and via a PostgreSQL
  trigger; actor FK SET_NULL preserves timestamp and audit snapshot evidence.
- R11 now records post-link fingerprint drift as a durable activation blocker
  without changing the prepared fingerprint. Re-preparation after drift in
  terminal conversion history requires a distinct approver attestation and
  retains the previous fingerprint in immutable history/outbox evidence.
- The API schema exposes withdrawn_by_id/withdrawn_at; global WITHDRAWN is
  exposed in the existing delegation UI status label and filter. No conversion
  activation controls were added.
- Migrations authorization.0014_s2_conversion_activation,
  authorization.0015_s2_correct_field_names and
  authorization.0016_actor_fk_set_null_evidence and authorization.0017_conversion_legacy_revocation_evidence are valid and applied to the
  local development PostgreSQL database only. Migration 0017 adds SET_NULL legacy-revocation actor evidence and updates the completed-row immutability trigger. Migration 0016 relaxes actor/
  timestamp pair constraints so SET_NULL actor deletion cannot erase durable
  governance, suspension or revocation timestamps.
- Initial regression verification: 248 passed, 27 skipped for the complete SQLite
  test suite; PostgreSQL D3.6b security suite 14 passed (FORCE RLS service
  activation/read, concurrency, expiry, governance cancel/re-propose/reject/
  APPLY_FAILED, audit/deletion, deduplication and completed-row trigger);
  frontend 45 passed, ESLint and TypeScript clean; Ruff clean; Django system
  check clean; migration drift check clean; OpenAPI 0 errors / 1 warning.
- A historical D3.3 migration rollback test was corrected to restore the
  latest migration graph, preventing later tests from running against an
  intentionally downgraded schema. The D3.5 withdrawal assertion now expects
  the approved global WITHDRAWN state.
- Branch: feat/1.2-d3.6b-s2-conversion-activation, based on main
  1a62b77. Work remains uncommitted and unpushed. No PR, merge, production
  conversion, notification dispatch, scheduler activation or deployment.
- **Next:** independent FCC QA and defect closeout. S3–S6 and production
  prerequisites remain outside this implementation.


### Fresh re-verification (2026-12-17)

- Complete SQLite suite: **249 passed, 27 skipped**. Skips are PostgreSQL/validation-environment gated; SQLite is functional evidence only.
- PostgreSQL D3.6b security suite: **14 passed** using the existing test database with --reuse-db; no drop or recreation.
- Frontend: **45 tests passed**; lint, TypeScript and production build passed. Ruff, Django system check, migration-drift check and git diff --check passed.
- OpenAPI: 0 errors, 1 duplicate operation-ID warning on delegation-grant list/detail GET routes.
- Authorization migration 0017_conversion_legacy_revocation_evidence was pending on the local development PostgreSQL database. Confirmed zero existing conversion rows, applied 0017, and verified migrations 0001-0017 applied with migrate --check clean. No production database was accessed.
- This was implementer re-verification, **not** independent FCC execution of the PostgreSQL/frontend suites. FCC independently reviewed the code and evidence and approved scoped PR preparation; R2/R4/R8/R9 remain deferred/not verified. No commit, push, PR, merge or deployment was performed.
