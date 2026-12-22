# MOVA — Project Status

**Last updated:** 20 December 2026
**Current baseline:** main at d6025ea
**Current development branch:** feat/1.2-d4-workflow-definitions
**Current increment:** Phase 1 — Platform Core, Increment 1.2-D4
**D4 status:** D4.0 discovery and D4.1-D4.5 are implemented and committed on the feature branch. Backend verification: 320 unit/integration tests passed. Frontend verification: 74 tests across 12 files, TypeScript, ESLint and the Next.js production build passed. PostgreSQL verification: 11 restricted-role RLS/constraint/trigger/concurrency tests passed; fresh migration and pre-D4-to-D4 upgrade checks passed on disposable databases. D4.4 PostgreSQL API/governance-path verification and independent FCC review remain outstanding.
**Release status:** Not deployed, not released and not in production use.

## Current position

MOVA is building the shared Platform Core needed by its future operational and financial modules. The current merged codebase covers the engineering foundation, identity and access, organisation profile, organisational structure, unit scopes and role administration, and part of the delegation redesign.

D4 is the current selected increment. It adds workflow definitions and governed configuration; it does not add workflow execution. The D4 worktree is isolated from the preserved D3.6b checkout.

## Status terms

- **Merged** — included in the stated repository baseline.
- **Implemented locally** — code exists in a local worktree but is not part of the stated baseline.
- **Verified** — the named checks were executed in the recorded environment.
- **Planned** — described in the architecture or roadmap but not implemented.
- **Deferred** — deliberately left for a later increment.
- **Not verified** — there is no suitable executed evidence for the claim.

## Platform Core delivery

| Increment | Scope | Current position |
|---|---|---|
| Foundation 0.1 / CI | Django, Next.js, PostgreSQL, Docker, migrations, tenant isolation and CI | Implemented; baseline checks and CI recorded in the implementation log |
| Increment 1.1 | Authentication, verified context and authorization foundation | Merged and verified |
| Increment 1.2 Slice B/C | Authenticated application shell and organisation profile | Merged; Slice C via PR #13 |
| D1 | Organisational structure, placements, relationships, assignments and reporting lines | Merged via PR #17 |
| D2 | Unit scopes, inheritance, sensitive boundaries and role administration | Merged via PR #18 |
| D3.6b S1 | Delegation conversion provenance, preparation and linkage | Merged via PR #29 |
| D3.6b S2 | Conversion activation, closure and legacy-authority handling | Merged via PR #30 |
| D4.0 | Workflow-definition discovery and implementation mapping | Completed as read-only discovery |
| D4.1 | Workflow persistence and lifecycle foundation | Implemented in the D4 feature branch (committed); covered by focused D4 tests, the 315-test SQLite unit/integration suite and 11 combined D4.1/D4.2 PostgreSQL security tests |
| D4.2 | Typed workflow schema and validation | Implemented in the D4 feature branch (committed); validator, schema-version persistence and partial-save synchronization covered by regression tests; 11 combined PostgreSQL security tests pass |
| D4.3 | Deterministic workflow simulation | Implemented in the D4 feature branch (committed); 25 focused SQLite simulation tests, 66 combined D4 SQLite tests and 315 full SQLite unit/integration tests pass; existing 11 PostgreSQL security tests re-run and pass; no schema change |
| D4.4 | Governance integration and organisation-scoped API | Backend implemented in the D4 feature branch (committed); 5 focused API tests passed; PostgreSQL/RLS verification remains for D4.6 |
| D4.5 | Operator interface | Implemented and committed; 74 frontend tests passed, TypeScript and Next.js production build passed; ESLint passed with no errors or warnings |
| D4.6 | Hardening | In progress; 11 restricted-role PostgreSQL security tests, fresh migration chain, pre-D4-to-D4 upgrade, 320 backend regressions and static checks passed. D4.4 PostgreSQL API-path verification, independent FCC review and final closeout remain |

## D3.6b status and separation

D3.6b S1 and S2 are included in main. The merged S2 work does not complete ADR-030 or the full D3.6b scope.

The following requirements remain deferred or not verified in S2:

| Requirement | Status |
|---|---|
| R1 | Pass |
| R2 | Deferred / not verified |
| R3 | Pass |
| R4 | Deferred / not verified |
| R5 | Pass |
| R6 | Pass |
| R7 | Pass |
| R8 | Deferred / not verified |
| R9 | Deferred / not verified |
| R10 | Pass for the implemented no-extension rule only |
| R11 | Pass |

S3–S6 remain outside the merged baseline. A separate local checkout at C:\Users\fortu\UTS\Projects\MOVA contains uncommitted D3.6b work and must be preserved unchanged. It is not the D4 worktree and its changes must not be described as merged or available on main. Any later integration must account for the migration sequence already used by D4's base.

## D4 workflow definitions

D4 follows Architecture v2.1 and ADR-032. The definition plane is being built before any domain consumes it.

**D4 discovery established the following:**

- Use a new Platform Core workflow-definition application and the existing modular-monolith structure.
- Derive tenant and organisation scope from verified membership context and enforce both application authorization and PostgreSQL FORCE RLS.
- Add only workflow.definition.read and workflow.definition.manage; do not change authorization evaluator semantics.
- Extend the existing GovernanceChange flow for publish and activate. Do not create a second governance framework.
- Keep published versions immutable and enforce active-version uniqueness transactionally and at database level.
- Use typed, namespaced stable-code guard operands for future domains; do not add premature foreign keys.
- Keep validation and simulation deterministic and side-effect-free, using synthetic values only.
- Support only unit_manager, requester_manager, non-monetary role_holder and functional_lead where existing services support them.
- Reject authority_holder and budget_holder until ADR-031 ApprovalAuthority is implemented.
- Immediate activation applies through the existing checker flow. Future-effective approvals remain unapplied until explicitly applied after their effective time; no scheduler is added.
- Withdrawal clears the active designation and permanently retires that version. Restoration requires a new version.

The current D4 worktree is:

- Path: C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions
- Branch: feat/1.2-d4-workflow-definitions
- Base: d6025ea22a4fda225f54378fda929e10e6995a5f
- Working state: D4.1-D4.5 implementation and documentation are committed and pushed on feat/1.2-d4-workflow-definitions. D4.6 hardening and outstanding verification remain.

**D4.1 implementation:**

- Added the `platform_core.workflow` Platform Core app and registered it in settings. No URLs or API endpoints were added.
- Added `WorkflowDefinition` and `WorkflowVersion` models with immutable tenant/organisation ownership, stable definition matcher and display fields, status and version concurrency metadata, version sequence, structured JSON configuration, lifecycle status and publication/activation/retirement evidence.
- Added constraints for organisation-scoped definition-code uniqueness, definition-scoped version-sequence uniqueness, one active version per definition (partial unique index), positive sequence/version values, valid statuses, lifecycle metadata consistency and actor/timestamp consistency.
- Added PostgreSQL-only migrations for tenant/organisation FORCE RLS (fail-closed without context), `mova_app` grants, immutable ownership, published-version content/evidence immutability, retirement terminality with no reactivation, lifecycle transition guards and deletion protection for published/active/retired versions.
- Registered only `workflow.definition.read` (non-sensitive, organisation-required) and `workflow.definition.manage` (sensitive, organisation-required) through the permission registry and action constants without changing evaluator semantics.
- Added an idempotent authorization seed migration (`0018_seed_workflow_definition_permissions`) granting both permissions only to existing system owner/admin roles.
- Added focused SQLite/functional tests and a gated PostgreSQL raw-role RLS/trigger/concurrency test module.

**D4.2 implementation:**

- Added `platform_core.workflow.validation` with a strict schema-version-1 document contract covering ordered stages, parallel approval groups with explicit quorum rules, typed supported resolvers and typed namespaced condition guards. Unknown fields/types, unsupported versions, deferred resolvers (`authority_holder`, `budget_holder`), unsupported operands/operators, invalid quorum bounds, contradictory configuration, invalid/dangling/circular references, duplicate identifiers and unsafe limits fail with deterministic stable codes, field paths and concise messages.
- Kept validation deterministic and side-effect-free: no database/resolver lookups, no writes, tasks, notifications, audit/outbox events or premature domain foreign keys. Schema validity is separate from runtime resolver availability.
- Added migration `workflow.0004_workflow_schema_version` with explicit nullable/backfilled `WorkflowVersion.schema_version` storage, positive/required constraints for validated+ statuses, and a PostgreSQL trigger guarding schema-version immutability after publication; existing FORCE RLS and lifecycle triggers remain intact.
- Integrated validation into `WorkflowVersion.clean()`/`save()` so invalid configurations cannot become `validated` (or be saved as published/active) through ordinary model paths; drafts may retain invalid configuration for editing. Published/active content immutability includes the stored schema version.
- Added 18 focused SQLite tests and a gated PostgreSQL security module covering schema-version storage constraints, immutability and continued tenant/organisation RLS isolation.

**D4.3 implementation:**

- Added `platform_core.workflow.resolvers` with read-only resolver adapters for `unit_manager` (including optional effective-dated ancestor fallback), `requester_manager` (solid reporting line only), non-monetary `role_holder` and `functional_lead`, using only existing identity, organisation-structure and role-assignment records at an explicit timezone-aware `as_of`. Deferred `authority_holder`/`budget_holder` and unsupported resolvers are rejected, never substituted. Missing, unresolved, ambiguous, invalid and unsupported outcomes are distinct.
- Added `platform_core.workflow.simulation` with typed `SimulationInput`/`SimulationResult` contracts, configuration-first validation, scalar/persisted context validation and snapshot consistency checks, ordered stage and parallel-group evaluation, group/stage conditions, `any`/`all`/`count`/`percentage` quorum evaluation, rejection/return-to-stage/resubmission handling and declarative SLA/policy passthrough. Results are structured, JSON-safe, field-addressed with stable codes and paths.
- Simulation is deterministic and read-only: no generated identifiers, wall-clock reads, network calls, instances, tasks, inbox records, assignments, business transactions, audit/governance records, outbox events, notifications, timers or jobs. It is tenant/organisation scoped and returns before any query for invalid configuration.
- Added 25 focused SQLite tests covering sequential/parallel workflows, quorum combinations, conditions, rejection/return/resubmission, resolver success/failure and edge rules, missing/insufficient context, unsupported resolvers, invalid configuration, tenant/organisation isolation, determinism, side-effect absence and result/warning/error structure.
- Added `docs/implementation/D4.3-DETERMINISTIC-WORKFLOW-SIMULATION.md`. D4.3 adds no schema change, migration, permission, API or frontend work.

**D4 verification status:** D4.1–D4.3 passed focused SQLite/functional tests (25 D4.3 focused; 66 combined D4.1–D4.3; 320 full unit/integration). The existing gated D4.1/D4.2 PostgreSQL security suite passed 11 raw-role tests (`mova_app` against disposable `mova_validation_d41`). D4.4 focused API tests passed 5 cases covering organisation scope, permissions, simulation evidence, maker/checker, future-effective apply, active-version replacement, withdrawal and restoration. D4.4 PostgreSQL/RLS and concurrency verification has not yet run; SQLite results are not PostgreSQL evidence. Docker volumes and local development data were not reset. D4.5 is implemented; D4.6 hardening remains. Independent FCC QA has not been performed; results are implementer-run.

**D4.4 implementation:**

- Extended the existing `GovernanceChange` types for workflow publication and activation and added the `authorization.0019_d4_workflow_governance` choices migration. No new permission codes or parallel governance framework were added.
- Added organisation-scoped API routes for definition listing/creation/detail/update, version listing/creation/detail/edit, validation, simulation, publication/activation proposals, retirement, active withdrawal and version/governance history. Read and manage permissions remain distinct; all mutations require direct `workflow.definition.manage` authority.
- Publication and activation proposals require a reason, effective date, expected definition/version values and a server-run successful simulation. The recorded preview stores a sanitised summary and configuration/input hashes without persisting approver IDs or email addresses.
- Reused existing maker/checker approval, rejection and explicit apply endpoints. Future-effective changes remain approved but unapplied until explicitly applied after their effective time. Activation retires the previous active version and activates the target under a single transaction with definition-first lock ordering and the existing active-version uniqueness constraint.
- Added Tier-1 draft/validated retirement and explicit active withdrawal with reason and transactional audit/outbox evidence. Published inactive versions cannot be retired through this safety path. Restoration creates a new draft from the last retained configuration.
- Added five focused SQLite API tests covering organisation scoping, read/manage permissions, maker/checker separation, future-effective apply, simulation evidence, active-version replacement, withdrawal and restoration. D4.4-specific PostgreSQL/RLS/concurrency tests remain for D4.6.
- Added `docs/implementation/D4.4-GOVERNANCE-AND-API.md`. No workflow runtime, tasks, inboxes, timers, notifications, scheduler or domain transactions were added.

## Implemented capabilities in the current baseline

- Tenant and organisation models, memberships and server-verified request context.
- Session authentication and CSRF-protected login/logout.
- Deny-by-default permission registry and role/assignment authorization.
- Organisation profile management with audit and transactional outbox.
- Organisational unit types, units, effective-dated placements and typed relationships.
- Effective-dated unit assignments and reporting lines; reporting lines do not grant permissions.
- Unit-scoped access, Tier-3 permission inheritance and sensitive-boundary controls.
- Organisation role and assignment administration using existing Tier-2 maker-checker governance.
- Delegation grant lifecycle and D3.6b conversion provenance/activation work within the merged S1/S2 scope.
- Disposable internal validation environment and scenario runner.

This list describes the current platform foundation. It does not mean the future business modules are available.

## Verification evidence

Results are milestone-specific and are recorded in IMPLEMENTATION_LOG.md.

| Increment | Recorded evidence |
|---|---|
| D1 | 97 backend unit/integration tests; 20 PostgreSQL RLS/security tests; separate PostgreSQL concurrent-move test; 37 frontend tests; lint, typecheck, build and browser verification passed |
| D2 | 121 backend unit/integration tests; 28 PostgreSQL RLS tests; 41 frontend tests; lint, typecheck and build passed |
| D3.6b S1 | 26 focused SQLite tests; 100-test regression set; 56 PostgreSQL security tests; independent review and re-verification recorded |
| D3.6b S2 | 249 backend tests passed, 27 skipped; 14 PostgreSQL security tests passed; 45 frontend tests passed; lint, typecheck, build, Ruff, Django and migration checks passed. FCC reviewed the scoped change and did not independently execute the PostgreSQL or frontend suites. |
| D4.1 (D4 feature branch) | 16 focused SQLite tests passed; 265 unit/integration tests passed at D4.1 gate (283 after D4.2); Ruff, Django check and migration-drift check passed. PostgreSQL: 7 D4.1 tests passed as restricted `mova_app` against disposable `mova_validation_d41` (FORCE RLS, triggers, uniqueness and concurrent activation); default `tests/security` run without PostgreSQL URLs skipped 28 modules at D4.1 gate. |
| D4.2 (D4 feature branch) | 18 focused SQLite tests passed; combined D4.1+D4.2 focused 41 passed after review corrections; 290 unit/integration tests passed at the D4.1/D4.2 closeout; Ruff, Django check and migration-drift check passed. PostgreSQL: migration `0004` applied, rolled back and reapplied; combined D4.1+D4.2 PostgreSQL security suite 11 passed (7 D4.1 + 4 D4.2 raw-role tests) as restricted `mova_app`; default `tests/security` invocation without PostgreSQL settings skipped 29 gated modules. |
| D4.3 (D4 feature branch) | 25 focused SQLite simulation tests passed; combined D4.1–D4.3 focused 66 passed; full unit/integration suite 320 passed after D4.4 API additions (SQLite functional evidence only); Ruff, Django check, migration-drift check and `git diff --check` passed. PostgreSQL: existing gated D4.1/D4.2 security suite 11 passed as restricted `mova_app` against disposable `mova_validation_d41`; D4.3 introduces no schema/migration and its simulation tests ran on SQLite only. |
| D4.4 (D4 feature branch) | 5 focused SQLite API tests passed; full unit/integration suite 320 passed; Ruff, Django check and migration-drift check passed; OpenAPI validation 0 errors/1 existing delegation warning. Migration `authorization.0019_d4_workflow_governance` updates GovernanceChange choices. D4.4-specific PostgreSQL RLS, database-role and concurrency verification has not been run. |

Do not combine these counts into a single current test total. SQLite results are functional evidence only; PostgreSQL/RLS claims require the recorded PostgreSQL runs.

## Planned after D4

- Complete the remaining D3.6b work and agree its integration with the D4 baseline.
- D5 module availability, entitlement and organisation activation.
- First consuming operational domains, beginning with requests/procurement and the Finance foundations required for controlled procure-to-pay.
- Inventory and stores, Finance completion, Projects & Grants, People & Workforce, Leave, Timesheets, Travel, Fleet, Assets and Governance/Performance.
- Payroll as a later domain.
- Offline synchronization and provider integrations in the phases set out in Architecture v2.1.

## Release and operational boundaries

- No production deployment or customer data is present in this development baseline.
- No production conversion, notification dispatch, deadline sweep or scheduler activation has been performed for D3.6b.
- D4 simulation uses synthetic data and does not create tasks, notifications, audit/outbox events, governance records or business transactions.
- D4.1-D4.5 implementation is committed and pushed on the feature branch. No merge, release or production deployment has occurred. Independent FCC QA has not been performed. D4.5 operator interface is implemented. Workflow runtime execution remains outside D4 scope.
- Docker volumes and local development data are to be preserved.
