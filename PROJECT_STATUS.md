# MOVA — Project Status

**Last updated:** 19 December 2026
**Current baseline:** main at d6025ea
**Current development branch:** feat/1.2-d4-workflow-definitions
**Current increment:** Phase 1 — Platform Core, Increment 1.2-D4
**D4 status:** Discovery and design complete; D4.1 has not started.
**Release status:** Not deployed, not released and not in production use.

## Current position

MOVA is building the shared Platform Core needed by its future operational and financial modules. The current codebase covers the engineering foundation, identity and access, organisation profile, organisational structure, unit scopes and role administration, and part of the delegation redesign.

D4 is the next selected increment. It adds workflow definitions and governed configuration; it does not add workflow execution. The D4 worktree is isolated from the preserved D3.6b checkout.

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
| D4.1–D4.6 | Persistence, schema, simulation, governance/API, UI and hardening | Not implemented |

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
- Working changes at the start of the documentation refresh: five untracked D4 planning/task documents; no D4 application code changes.

D4.1 persistence and lifecycle work has not started. This documentation refresh does not change that status.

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
- D4 simulation must use synthetic data and must not create tasks, notifications, audit/outbox events or business transactions.
- No commit, push, pull request, merge, release or deployment is part of the current documentation refresh.
- Docker volumes and local development data are to be preserved.
