# Increment 1.2-D1 - Organisational Structure Foundation (Implementation Plan / Hand-off)

**Status:** IMPLEMENTED (D1.1-D1.7) on branch `feature/d1-org-structure`, verified locally 2026-12-14 (see `IMPLEMENTATION_LOG.md` D1 entry and `PROJECT_STATUS.md` for exact test counts, PostgreSQL concurrency evidence and browser screenshots); merge via pull request pending required CI at the time of writing. Derive implementation strictly from Architecture v2.1 Sections 7/10 and ADR-028, ADR-029 (scope groundwork only), ADR-033, ADR-034 (Tier-1/Tier-2 classification for moves). No delegation API, no unit-layout/RLS, no workflow in D1.

**Baseline:** `main` at `8dea00c` + Architecture v2.1 documentation PR. Existing surfaces to preserve: tenant/org context resolution, permission catalogue + deny-by-default evaluator, `Organization` profile API, `Site` probe API, audit+outbox single-transaction pattern, FORCE RLS/migrator discipline.

## Parts (each independently testable; merge as one increment or stacked PRs per review preference)

### D1.1 Unit types and organisational units
- Platform-seeded unit-type catalogue (code immutable, label extensible) with capability flags (`can_contain`, `is_cost_bearing`, `is_location`); org-defined types deferred to D2 governance (ADR-028 Q1 resolution).
- `OrganizationalUnit`: tenant_id, organization_id, type, unique code per org among non-retired, name, status (active/suspended/retired; retire-never-delete when referenced). Root `legal_entity` unit auto-created per existing organisation (backfill, D1.5).
- Permissions (new codes, seeded): `organization.structure.read`, `organization.structure.manage`. APIs: unit-type list, unit CRUD, tree read `GET ...?at_date=` (current default).
- Tests: catalogue seeding idempotency; CRUD permission denials (cross-org/cross-tenant, missing permission); retire-not-delete.

### D1.2 Effective-dated placements and hierarchy integrity
- `UnitPlacement`: unit, parent unit (nullable = org root), `valid_from/valid_to`, reason, recorded_by. Exactly one open placement per unit (partial unique on open period). History rows immutable - moves close + open.
- Traversal by recursive CTE over placements with validity filter (ADR-033 - **no closure table**). Indexed (tenant, organization, parent, valid_from).
- Cycle prevention: service-layer reject if new parent is unit or in its (CTE) subtree; DB cycle-check trigger as defence in depth (INSERT/UPDATE/recursive); subtree row locks in deterministic order. **Concurrency acceptance test:** opposing concurrent reparents (A-under-B vs B-under-A) leave exactly one winner + acyclic tree.
- Large-subtree moves are Tier-2 (ADR-034): reason required, impact preview (subtree size). Smaller moves Tier-1 audited.
- Tests: move history/as-at tree, backdated placement, cycle attempts, concurrent opposing moves, rollback leaves no partial placement.

### D1.3 Typed non-structural relationships
- `UnitRelationship`: from/to unit, governed type list (supports, operates, serves, hosts, funded_by, administratively_attached_to, functional_for), effective period, note. MUST NOT affect containment/CTE traversal.
- Tests: relationship CRUD + denial cases; prove closure/tree results unchanged by relationships.

### D1.4 Site-to-unit link and safe backfill
- `Site.home_unit` nullable FK -> unit (tenant/org consistency enforced). Backfill migration: one `site` unit per existing Site + home_unit set + root unit per organisation; **idempotent and reversible**; run order: schema -> seed types -> root units -> site units -> link. Verified on clean DB and on a DB seeded from `seed_development` data.
- Tests: backfill idempotency (re-run no-op), FK tenant/org mismatch rejected, existing site APIs unchanged for null home_unit.

### D1.5 UnitAssignment and ReportingLine
- `UnitAssignment`: user, unit, kind (member/manager/deputy_manager/acting_manager/functional_lead/operational_lead/project_member-reserved), `is_primary` (max one primary per user+org), effective period, status, assigned_by, reason. Uniqueness per (user, unit, kind, overlapping period); at most one primary manager per unit per instant (DB partial-unique + service check).
- `ReportingLine`: user -> manager-user, unit context, solid/dotted, effective-dated, multiple allowed. **Routing-only: no authorization code may read it** (grep-auditable).
- APIs under `organization.unit_assignment.manage`; transfers close/open rows; audit + outbox `unit_assignment.*` in same transaction (existing pattern).
- Tests: overlapping/primary uniqueness, expired/suspended assignment not resolved as manager, cross-org/tampered IDs denied, history preserved on transfer/exit.

### D1.6 API authorization and tenant/organisation isolation
- All D1 endpoints: server-resolved context only (existing middleware), deny-by-default evaluator, reason-coded denials, audit+outbox, OpenAPI updated. New tables: `tenant_id` (+`organization_id` where org-scoped), FORCE RLS policies for `mova_app`, migrator-owned DDL, `SET CONSTRAINTS ALL IMMEDIATE` discipline (Slice C lesson).
- Tests: RLS suite extension (cross-tenant/cross-org read+write denial at DB level, tampered selector), evaluator denial tests per endpoint, migration up/down on empty DB, `makemigrations --check` clean.

### D1.7 Minimal usable UI
- Organisation tree view (read) + unit create/move (permission-gated) + assignment admin (list/create/end) screens in existing shell; Sites nav "Planned" label removed only for surfaces actually delivered. Frontend gating is presentation only; browser-verify with screenshots (dev data) as Slice C closeout did.

## Dependencies within D1
D1.1 units/types -> D1.2 placements -> D1.3 relationships (parallel-safe after D1.1) -> D1.4 backfill (after D1.1) ; D1.5 assignments (after D1.1) ; D1.6 cross-cutting (each part ships with its RLS/tests, not as a final sweep) ; D1.7 last.

## Migration risks and mitigations
- Backfill on seeded/production-shaped data: idempotent data migration, dry-run counts, reverse tested on scratch DB first.
- Partial-unique open-placement/manager constraints vs legacy data: none exists (new tables only) - additive only, no destructive change to Organization/Site/memberships.
- Cycle trigger recursion depth: no arbitrary depth cap; test deep tree (e.g. 50 levels).
- FORCE RLS + deferred FK triggers: apply Slice C `SET CONSTRAINTS ALL IMMEDIATE` pattern; clean-DB migration is an acceptance gate.

## Acceptance criteria (all must be evidenced, none assumed)
1. Tree + as-at-date queries correct after moves/backdated placements; cycles impossible (serial + concurrent tests pass).
2. Site.home_unit backfilled idempotently; existing org-profile/site flows regression-green.
3. Assignments/reporting lines CRUD with denials, history, audit+outbox; ReportingLine provably unused by authorization.
4. Cross-tenant/cross-org denial proven at API **and** PostgreSQL RLS level; SQLite results never presented as RLS proof.
5. Backend unit/integration + RLS suites, frontend tests/lint/typecheck/build, Ruff, Django check, migration-drift + clean-DB migration, OpenAPI validation - executed and recorded in IMPLEMENTATION_LOG.md with commit/environment/date; required-checks green on PR.
6. Browser verification of tree/assignment UI with genuine screenshots; `PROJECT_STATUS.md`/ROADMAP updated in the same PR (Implemented vs Verified distinguished).

## Explicitly out of D1
Unit scopes/inheritance (D2), ApprovalAuthority + delegation redesign/API (D3, ADR-030 gate), workflow (D4), module activation machinery (D5), org-defined unit types, site address/warehouse masters, project units beyond the interim type.

## Implementation integrity refinements (resolved pre-build, 2026-12-13)

1. **Temporal overlap (placements/assignments/reporting lines/relationships):** all periods are half-open `[valid_from, valid_to)` with `valid_to IS NULL` = open-ended. Overlap is prevented by service-layer overlap queries executed **inside an organisation-scoped advisory transaction lock** (`pg_advisory_xact_lock` keyed by organisation id on PostgreSQL; no-op on SQLite where tests are single-writer). PostgreSQL `EXCLUDE` constraints with `btree_gist` were evaluated and **rejected for D1**: the extension requires elevated privileges the `mova_migrator` role may not hold in customer-hosted profiles, and exclusion constraints cannot be expressed portably for the SQLite unit suite - the locked service check is the portable enforcement, with PG triggers (below) as defence in depth. If a future profile proves extension availability, exclusion constraints can be added additively without model changes.
2. **Backdated moves are interval-preserving splits:** a move at `effective_at` truncates the placement covering that instant to end at `effective_at` and inserts the new-parent placement from `effective_at` to the truncated row's previous end. Coverage stays continuous - no overlaps, gaps or rewrites of earlier history. `effective_at` before the unit's first placement, or not after the covering placement's start, is rejected.
3. **Exactly one valid placement per active unit at any instant** follows from (1)+(2) plus initial-placement-on-create; the `legal_entity` root unit is the designated organisation root (its placement has `parent_unit = NULL` and it can never be moved).
4. **Primary manager:** overlapping `kind=manager` rows per unit are rejected for **every overlapping instant** (service overlap query under the org lock), not only currently-open rows. `is_primary` (membership) is restricted to `kind=member` and overlap-checked per (user, organisation).
5. **Locking + cycle check:** hierarchy mutations take the org advisory lock first, then re-run the recursive-CTE subtree cycle check **after** acquiring it - opposing concurrent moves serialise; exactly one wins. A PostgreSQL `BEFORE INSERT/UPDATE` trigger on placements re-checks ancestry at `valid_from` as defence in depth (no depth cap).
6. **Backfill sequence (single, deterministic, idempotent):** seed unit types -> create missing `legal_entity` root per organisation (+root placement) -> create `site` unit per existing Site (code `site:<site_code>`, placement under root) -> set `Site.home_unit`. `get_or_create` on natural keys throughout; re-running is a no-op. Reverse: unlink sites, delete D1-created site/root units and their placements, delete seeded types.
7. **ReportingLine prohibition** is enforced structurally: `authorization/services.py` must not import identity assignment models; a test greps the authorization package for `ReportingLine`/`UnitAssignment` imports and asserts evaluation results are unchanged by reporting lines.
