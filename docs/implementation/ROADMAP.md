# MOVA Implementation Roadmap

Derived from Architecture v2.1 (superseding the v2.0 Section 27 sequencing where revised). Only the current increment is approved for implementation. Historical phase records are preserved; nothing is marked complete without implementation evidence in `IMPLEMENTATION_LOG.md`.

## Phase plan (revised v2.1)

| Phase | Scope | Exit condition | Status |
|---|---|---|---|
| 0 - Engineering foundation | Repo, CI, environment, standards, Next/Django skeleton, PostgreSQL, tenant context, migrations, observability, ADRs, security baseline | Fresh environment reproducible; CI and tenant-isolation foundation proven | **VERIFIED LOCALLY AND IN REMOTE CI** (Foundation 0.1; CI green since 2026-12-05) |
| 1 - Platform core | Tenant/org hierarchy & structure, identity, permissions/scopes, approval authority & safe delegation, workflow definitions/versioning/simulation, configuration governance, org CMS, audit, documents, notifications, module entitlements/activation | Customer configures organization, structure, roles, authority, policies, forms and approvals without code changes | **IN PROGRESS** - Increment 1.1 verified; Increment 1.2 Slice A merged (PR #1); Slice B merged (PR #11, `8426f1c`); Slice C merged (PR #13, `0708b1b`); Architecture v2.1 + ADR-028..036 accepted (`e694592`); Increment 1.2-D1 merged (PR #17, ea3dd7e); Increment 1.2-D2 implemented and verified locally 2026-12-14 (merge pending required CI at time of writing). **Next: Increment 1.2-D3 (below). Not yet implemented/planned increments are not complete.** |
| 2 - First workflow-consuming operational domains | Executable workflow engine (instances/snapshots/timers via durable worker, ADR-020) proven through a real domain; requests and procurement (requisition -> approval -> financial review/clearance -> authority -> sourcing/PO -> receipt/service acceptance -> invoice match -> payment -> reconciliation) with **Finance foundations** (chart/budget control/commitments/cash records, posting services) sufficient for those flows | End-to-end request/procure-to-pay lifecycle with approval != payment, SoD and authority enforced | Planned - does **not** depend on unfinished Payroll or Timesheets |
| 3 - Operational & financial domains | Procurement completion, Inventory/stores, Finance completion (double-entry GL, AP/AR, advances/liquidation, claims, reconciliation, close), Projects & Grants, People & Workforce, Leave & Absence, Timesheets & Effort Allocation, Travel, Fleet, Assets, Logistics | Connected operational/financial lifecycles; project/grant and donor reporting work; timesheets feed costing where configured | Planned (sequenced by dependency, below) |
| 4 - Payroll & governance completion | Payroll Management (after People, Timesheets inputs and Finance foundations mature), Governance/Compliance completion, advanced reporting/integrations | Payroll lifecycle (calculated != approved != posted != paid) with Finance-owned postings; jurisdiction packs validated per country | Planned - Payroll is a **future** domain, not a Phase 3 blocker |
| 5 - Field/offline/integrations | PWA offline workspace, sync protocol/conflicts (Timesheets drafts offline-tolerant), provider adapters | Offline flows pass tests; connectors reconcile safely | Planned (offline foundations/design in Phases 0-1; full sync phased) |
| 6 - Intelligence and deployment breadth | Analytics/read models, dedicated/customer-hosted/hybrid profiles, DR/PITR proof, SSO (ADR-014), enterprise operations | All deployment profiles meet acceptance, incl. restore-tested DR | Planned |

## Increment 1.2 sequencing (Platform Core completion)

| Increment | Scope | Depends on | Status |
|---|---|---|---|
| 1.2-D1 - **Organisational Structure Foundation (IMPLEMENTED, locally verified; merge pending)** | Unit types + units; effective-dated placements & hierarchy integrity (cycles, concurrent opposing moves); typed non-structural relationships; `Site.home_unit` + safe backfill; `UnitAssignment` + `ReportingLine`; API authorization + tenant/org isolation; tests, migrations, minimal usable tree/assignment UI | ADR-028, ADR-033 | **Implemented and verified locally 2026-12-14** (97 backend tests, 20 PostgreSQL RLS tests + PG service concurrency test, 37 frontend tests, real-Chrome browser verification with screenshots). Breakdown: [`D1-ORGANISATIONAL-STRUCTURE-FOUNDATION-PLAN.md`](D1-ORGANISATIONAL-STRUCTURE-FOUNDATION-PLAN.md). No delegation API, unit scopes, authority, workflow or module activation included. |
| 1.2-D2 - Unit scopes + role administration **(IMPLEMENTED, locally verified; merge pending)** | Generalised AccessScope (unit kind), per-permission inheritance, sensitive_boundary, role editor + effective-access/impact preview, Tier-2 maker-checker governance | D1; ADR-029, ADR-034 | **Implemented and verified locally 2026-12-14** (121 backend unit/integration tests, 28 PostgreSQL RLS tests + 1 skipped, 41 frontend tests, production build, real-Chrome browser verification with screenshots). Record: [D2-UNIT-SCOPES-ROLE-ADMINISTRATION-PLAN.md](D2-UNIT-SCOPES-ROLE-ADMINISTRATION-PLAN.md). Legacy delegation evaluation remains (ADR-030, D3); no delegation API added. |
| 1.2-D3 - Approval authority + safe delegation | `ApprovalAuthority` + resolver; **ADR-030 delegation redesign before any delegation API**; audit acting-as fields; SoD v1 | D2; ADR-030, ADR-031 | Planned |
| 1.2-D4 - Workflow definitions | Workflow module: definitions, immutable versions, typed stage schema, simulation/validation, Tier-2 publication. No execution engine yet | D3; ADR-032, ADR-034, ADR-020 (worker - execution only) | Planned |
| 1.2-D5 - Module catalogue controls (v2.1 addition) | Platform availability / tenant entitlement / organisation activation machinery + dependency checks (ADR-035) sequenced with the first activatable business module; Core built first | D4 or first consuming module | Planned |

## Dependency logic (why this order)

- **Structure before authority/workflow:** approver resolution, scopes and snapshots all consume placements/assignments (D1); authority (D3) consumes scopes (D2).
- **Delegation never precedes ADR-030:** the current whole-bundle delegation evaluation must be redesigned and tested before any delegation endpoint exists.
- **Execution with a consumer:** workflow execution (Phase 2) ships inside requests/procurement, not as an unused engine; Finance *foundations* (posting services, budget commitments) are pulled into Phase 2, while the full GL suite completes in Phase 3 - foundations early, completion phased.
- **Timesheets designed now, built late-Phase-3:** needs People records, Projects/work-order dimensions and workflow/authority maturity; it must not block, and is not blocked by, Payroll activation.
- **Payroll last among People domains:** needs mature People + Finance posting services; statutory packs are per-jurisdiction validation work (Architecture v2.1 Section 8.4), never core hard-coding.
- Production-readiness gates (fresh+upgrade migrations, tenant-isolation/security release-blocking, backup/restore proof, deployment profiles, DR, SSO) remain visible in Phases 5-6 and in `docs/testing/STRATEGY.md`; offline sync phases are not dropped by resequencing business modules.

## Foundation 0.1 milestones (historical, complete)

| Milestone | Outcome |
|---|---|
| M0.1 | Repository and engineering governance |
| M0.2 | Reproducible development environment and Docker foundation |
| M0.3 | Next.js and Django application skeleton |
| M0.4 | PostgreSQL integration and migrations |
| M0.5 | Tenant and organization foundations |
| M0.6 | RLS and tenant-isolation tests |
| M0.7 | CI, quality checks and operational documentation |
