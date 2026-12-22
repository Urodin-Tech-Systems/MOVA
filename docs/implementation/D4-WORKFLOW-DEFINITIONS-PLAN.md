# D4 — Workflow Definitions

**Date:** 20 December 2026
**Current position:** D4.0 discovery and D4.1?D4.5 are implemented locally and uncommitted. D4.6 hardening is in progress; PostgreSQL restricted-role, fresh/upgrade migration, concurrency and full backend regression checks have passed. D4.4 PostgreSQL API-path verification and independent FCC review remain.
**Architecture:** MOVA Enterprise System Architecture v2.1
**Related decisions:** ADR-020, ADR-031, ADR-032 and ADR-034.

## 1. Purpose

D4 adds workflow definitions to Platform Core. An organisation will be able to configure approval routes as structured, versioned data rather than having each business module hard-code its own route.

The increment covers workflow definitions, immutable versions, typed stages and routing rules, validation, synthetic-data simulation, governed publication and activation, withdrawal, and a structured operator interface.

D4 does not execute workflows. Workflow instances, approval tasks, transaction snapshots, inboxes, timers, SLA clock execution, reminders, escalation workers and domain transactions are outside this increment.

## 2. Architecture and data boundaries

- Keep the existing Django modular monolith, Next.js/TypeScript frontend and PostgreSQL system of record.
- A workflow definition belongs to one organisation and carries the tenant and organisation identifiers required by the existing data model.
- Derive tenant and organisation context from authenticated memberships. Client-supplied identifiers are selectors, not proof of access.
- Enforce access in the API and PostgreSQL FORCE RLS, following existing patterns.
- Published workflow versions are immutable. A change after publication creates a new version.
- Enforce one active version per definition in the service transaction and at database level.
- Reuse the existing GovernanceChange framework and accepted architecture decisions.

## 3. Definition schema

The schema is strict and versioned. It supports sequential stages, parallel approval groups with explicit quorum rules, typed approver resolvers, typed condition guards, explicit outcomes, resubmission configuration, SLA/reminder/escalation policy configuration, and per-stage reassignment/delegation policy flags.

Unknown fields, unsupported schema versions, invalid transitions, invalid quorum, incompatible guard types, unreachable stages, unsupported resolver tokens and unsafe SLA bounds must be rejected. Arbitrary Python, JavaScript, SQL, templates, eval or user-supplied expressions are not part of the schema.

## 4. Resolver support

D4 supports only resolver rules backed by services that exist in the current platform:

| Resolver | D4 support |
|---|---|
| unit_manager | Supported, including ancestor fallback where the existing assignment service supports it |
| requester_manager | Supported through the existing ReportingLine |
| role_holder | Supported for non-monetary roles only |
| functional_lead | Supported where existing assignment/role services provide the relationship |
| authority_holder | Not supported until ADR-031 ApprovalAuthority is implemented |
| budget_holder | Not supported until ADR-031 ApprovalAuthority is implemented |

The validator, API, simulation and UI must reject authority_holder and budget_holder. Do not replace them with another resolver or imply monetary authority exists.

Configuration validity and runtime resolver availability are separate checks. A structurally valid workflow may have a vacant or unresolved approver when simulated. Report that result clearly; do not invent or silently substitute a person.

Acting and deputy fallbacks may be represented only where existing accepted assignment services support them. D4 does not implement timed escalation.

## 5. Guards and simulation

Future-domain guard operands use typed, namespaced stable codes. Simulation receives synthetic values for those operands. Do not add foreign keys to domain catalogues that do not yet exist.

Validation and simulation must be deterministic and side-effect-free. Simulation reports the selected path, matching guards, stage order, resolver outcomes and unresolved approvers. It must not create workflow instances, tasks or assignments; send notifications; write audit or outbox events; change business records; persist real approver assignments; or use production/personal data.

Simulation output is an inspection result, not an approval decision.

## 6. Publication, activation and withdrawal

Use the existing GovernanceChange framework and Tier-2 maker-checker controls for publication and activation. The maker and checker must differ. Require a reason, impact preview, effective date and optimistic concurrency check.

- An immediately effective activation is applied synchronously through the existing checker-approval flow.
- A future-effective activation remains approved but unapplied until it is explicitly applied after its effective time.
- Do not add a scheduler, timer or worker for future activation.
- Publication freezes the version.
- Activation switches the active version transactionally and records the effective instant.
- Withdrawal clears the active designation and permanently retires that version.
- A retired version cannot be reactivated. Restoration requires a new version and the normal publication/activation process.
- Draft retirement and active withdrawal remain direct-authorised, audited Tier-1 safety actions under ADR-034.

Audit and outbox evidence for state changes must be written transactionally. Failed transactions must not leave partial state.

## 7. API and operator interface

The API follows existing DRF patterns and separates read from management permissions. It will provide organisation-scoped definition listing/detail, draft creation and editing, validation, simulation, version history and governance actions.

The only new permission codes in D4 are workflow.definition.read and workflow.definition.manage. Do not change authorization evaluator semantics, permission inheritance or security boundaries.

The Next.js interface uses the existing application shell and permission-aware navigation. It will provide a structured definition editor, stage and guard configuration, validation feedback, simulation results, version history and publication/activation controls with an impact preview.

D4 does not include a BPMN designer or free-form expression editor. The API remains the security boundary even when the UI hides an action.

## 8. Delivery slices

1. **D4.0 — Discovery and design:** map tenant/org context, authorization, resolver services, governance, audit/outbox, API and frontend conventions; identify unsupported resolver rules. Complete.
2. **D4.1 — Persistence and lifecycle:** app, models, migrations, permissions, constraints, FORCE RLS, immutable version enforcement and concurrency tests. Implemented locally; SQLite and gated PostgreSQL evidence recorded.
3. **D4.2 — Schema and validation:** typed schema, parser, semantic validation and negative tests. Implemented locally; focused SQLite and gated PostgreSQL evidence recorded.
4. **D4.3 — Simulation:** deterministic read-only simulation using synthetic data and side-effect tests. Implemented locally; 25 focused tests passed.
5. **D4.4 — Governance and API:** extend GovernanceChange, add endpoints, audit/outbox evidence and authorization tests. Backend slice implemented locally; 5 focused API tests passed. D4.4 PostgreSQL verification remains for D4.6.
6. **D4.5 — Operator interface:** definition list/editor, stage and approval-group configuration, typed guard entry, validation, simulation, version history and governance controls. Implemented locally; 48 frontend tests passed, TypeScript passed and ESLint has no errors. Production build verification is pending local dependency installation.
7. **D4.6 — Hardening:** fresh and upgrade migrations, PostgreSQL RLS/constraint/concurrency tests, independent review, defect resolution and documentation closeout. Planned.

## 9. Acceptance criteria

D4 is complete when organisations can manage definitions only within their own scope; the schema supports the approved typed stages, quorum, guards and resolver rules without executable expressions; invalid schemas return actionable errors; simulation is deterministic and side-effect-free; publication and activation use the existing maker-checker flow; published versions cannot be edited or deleted; concurrent activation cannot create multiple active versions; withdrawal permanently retires a version; API authorization and PostgreSQL FORCE RLS enforce tenant and organisation isolation; governance evidence is transactional; and all relevant migrations, tests and independent review are complete.

No workflow execution records, tasks, timers, notifications or domain transactions may be created in D4.

## 10. Worktree boundaries

D4 is being developed in the isolated worktree:
- C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions
- Branch: feat/1.2-d4-workflow-definitions
- Base: d6025ea22a4fda225f54378fda929e10e6995a5f

The separate C:\Users\fortu\UTS\Projects\MOVA checkout contains uncommitted D3.6b work. It is not part of this worktree and must remain untouched. D3.6b S3–S6 are not included in the current D4 base. Any later integration must account for the migration sequence already used by D4.

Git publication, merge, release, deployment and production operations are separate actions. None is part of D4 implementation unless separately directed.
