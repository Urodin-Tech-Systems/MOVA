# MOVA Implementation Roadmap

This roadmap follows [Architecture v2.1](../architecture/MOVA_Enterprise_System_Architecture_v2.1.md) and the accepted ADRs. It shows the intended delivery order and the actual position of the current increments. Detailed implementation and test evidence stays in the [Implementation Log](../../IMPLEMENTATION_LOG.md).

## Delivery plan

| Phase | Scope | Exit condition | Status |
|---|---|---|---|
| 0 — Engineering foundation | Repository, CI, development environment, Django/Next.js foundation, PostgreSQL, tenant context, migrations, security baseline and engineering documentation | Reproducible development setup; CI and tenant-isolation foundation verified | **Implemented and verified** |
| 1 — Platform Core | Tenant/org structure, identity, authorization, scopes, authority, delegation, workflow definitions, configuration governance, audit/events, documents, notifications and module controls | An organisation can manage its structure, access and operating configuration without ordinary policy changes requiring code changes | **In progress.** D1 and D2 are merged. D3.6b S1 and S2 are merged. D4.0 discovery and D4.1–D4.5 are implemented locally and uncommitted. Backend evidence: 320 SQLite unit/integration tests and 5 focused D4.4 API tests. Frontend evidence: 48 tests across 11 files, TypeScript and the Next.js production build passed. ESLint passed with no errors or warnings. Existing D4.1/D4.2 PostgreSQL evidence: 11 security tests. D4.4/D4.5 PostgreSQL/RLS verification, D4.6 hardening, remaining D3.6b and D5 work are outstanding. |
| 2 — First consuming domains | Workflow execution, requests and procurement, with the Finance foundations needed for budget control, commitments and payment records | A controlled request-to-procure-to-pay lifecycle with approval, commitment, receipt, payment and reconciliation kept distinct | Planned |
| 3 — Operational and financial domains | Procurement completion, Inventory/Stores, Finance completion, Projects & Grants, People & Workforce, Leave, Timesheets, Travel, Fleet, Assets and Logistics | Connected operational and financial records, project/grant costing and reporting | Planned |
| 4 — Payroll and governance completion | Payroll, Governance/Compliance, advanced reporting and integrations | Payroll lifecycle and Finance-owned postings; jurisdiction-specific rules validated before use | Planned. Payroll is a later domain, not a prerequisite for People Operations or Timesheets. |
| 5 — Field operations and offline | PWA workspace, durable command outbox, synchronization, conflict handling and provider adapters | Offline flows reconcile safely with server-authoritative records | Planned |
| 6 — Intelligence and deployment | Management intelligence, deployment profiles, resilience, backup/recovery, operational monitoring and customer-hosted support | Deployment and operational requirements verified for the selected model | Planned |

## Current Platform Core sequence

| Increment | Scope | Status |
|---|---|---|
| Foundation 0.1 / CI | Repository and runtime foundation, database roles, RLS, CI | Implemented and verified |
| Increment 1.1 | Authentication, verified context and authorization foundation | Merged and verified |
| Increment 1.2 Slice B/C | Authenticated application shell and organisation profile | Merged; Slice C via PR #13 |
| D1 | Organisational structure, placements, relationships, assignments and reporting lines | Merged via PR #17 |
| D2 | Unit scopes, inheritance, sensitive boundaries and role administration | Merged via PR #18 |
| D3.6b S1 | Delegation conversion provenance, preparation and linkage | Merged via PR #29 |
| D3.6b S2 | Conversion activation and closure | Merged via PR #30 |
| D3.6b S3–S6 | Remaining notification/deadline, evaluator and closeout work | Not part of current main; S3 work is preserved in a separate local checkout |
| D4.0 | Workflow-definition discovery and implementation mapping | Complete |
| D4.1 | Persistence and lifecycle foundation | Implemented locally (uncommitted); covered by focused D4 tests, the current 320-test SQLite unit/integration suite and 11 combined D4.1/D4.2 PostgreSQL security tests |
| D4.2 | Typed schema and validation | Implemented locally (uncommitted); 18 focused SQLite tests and 3 PostgreSQL schema-constraint/RLS tests passed; migration `0004` adds explicit schema-version storage |
| D4.3 | Deterministic simulation | Implemented locally (uncommitted); 25 focused SQLite simulation tests and 66 combined D4.1–D4.3 tests passed; full SQLite unit/integration suite now 320 passed after D4.4 additions; existing 11 PostgreSQL security tests passed; no schema change |
| D4.4 | Governance integration and API | Backend implemented locally (uncommitted); 5 focused SQLite API tests passed; PostgreSQL/RLS and concurrency verification remains for D4.6 |
| D4.5 | Structured operator interface | Implemented locally (uncommitted); 48 frontend tests, TypeScript and Next.js production build passed; ESLint passed with no errors or warnings |
| D4.6 | Hardening | In progress; restricted-role PostgreSQL security, fresh/upgrade migrations and full backend regression passed. D4.4 PostgreSQL API-path verification and independent review remain |
| D5 | Module availability, entitlement and organisation activation | Planned |

## D4 — Workflow Definitions

D4 builds the definition plane described by ADR-032. It gives each organisation a way to configure approval routes without embedding route-specific logic in each business module.

D4 includes:

- Organisation-scoped workflow definitions and immutable versions.
- Sequential stages, parallel approval groups and explicit quorum rules.
- Typed approver resolvers and typed condition guards.
- Strict schema validation and useful validation errors.
- Deterministic simulation using synthetic transaction attributes.
- Governed publication and activation through the existing Tier-2 governance flow.
- Version history, safe retirement/withdrawal and a structured operator interface.

D4 does not include workflow execution, instances, approval tasks, transaction snapshots, inboxes, timers, SLA clock execution, reminders, escalation workers, notification delivery or business-domain transactions. Those capabilities belong to later work and depend on the relevant execution and worker decisions.

### Resolver support

D4 supports only the resolver rules backed by existing services:

- unit_manager, including supported ancestor fallback;
- requester_manager, using the existing ReportingLine;
- role_holder, for non-monetary roles;
- functional_lead, where the existing assignment model supports it.

authority_holder and budget_holder are not supported in D4. They remain deferred until ADR-031 ApprovalAuthority is implemented. The validator, API, simulation and UI must reject these values rather than substituting another resolver.

A structurally valid definition can still have a vacant or unresolved approver at simulation time. Configuration validity and runtime resolver availability are separate results.

### Governance and effective dates

Publication and activation use the existing GovernanceChange mechanism. The maker and checker must differ, and the change requires a reason, impact preview, effective date and optimistic concurrency check.

An immediately effective activation is applied synchronously through the existing checker-approval flow. A future-effective activation remains approved but unapplied until it is explicitly applied after its effective time. No scheduler or worker is added in D4.

Withdrawal clears the active designation and permanently retires that version. A retired version cannot be reactivated; restoration requires a new version followed by the normal publication and activation process.

## Worktree and integration boundaries

D4 is being developed in the isolated worktree:

- Path: C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions
- Branch: feat/1.2-d4-workflow-definitions
- Base: d6025ea22a4fda225f54378fda929e10e6995a5f

D4.1, D4.2, D4.3 and the D4.4 backend governance/API implementation are present as uncommitted local changes in this worktree. SQLite/functional checks passed (320 unit/integration tests, including 25 focused D4.3 simulation tests and 5 focused D4.4 API tests). The existing D4.1/D4.2 PostgreSQL security suite passed 11 raw `mova_app` FORCE RLS/trigger/constraint tests; D4.4-specific PostgreSQL/RLS and concurrency verification has not run. Independent FCC QA has not been performed. D4.5 UI and D4.6 hardening remain. All implemented work is local, not merged.

The separate C:\Users\fortu\UTS\Projects\MOVA checkout contains uncommitted D3.6b work. It is not part of this worktree and must remain untouched. D3.6b S3–S6 are not included in the current D4 base. Any later integration must account for the migration numbers already used by the D4 branch.

## Delivery rules

1. Keep each increment within its stated scope.
2. Inspect the existing implementation before choosing service or model boundaries.
3. Preserve accepted architecture decisions. A material deviation needs a documented ADR.
4. Record actual test commands, results, environment and limitations in the implementation log.
5. Keep SQLite functional tests separate from PostgreSQL/RLS evidence.
6. Do not describe a planned capability as implemented.
7. Keep local data and Docker volumes intact.
8. Git publication, merge, release and deployment are separate actions and are not implied by implementation work.
