# D4.0 — Workflow Definitions Implementation Map

**Status:** Discovery and design complete. D4.1 has not started.
**Base:** d6025ea22a4fda225f54378fda929e10e6995a5f
**Branch:** feat/1.2-d4-workflow-definitions

## Existing platform integration points

| Concern | Existing platform | D4 approach |
|---|---|---|
| Tenant and organisation context | Verified membership middleware and tenant/org context | Derive scope server-side; validate organisation selector; fail closed; apply tenant and organisation RLS |
| Authorization | Permission registry, HasTenantContext, HasActionPermission and evaluate_authorization | Add only workflow.definition.read and workflow.definition.manage; reuse existing authorization |
| Organisation structure | Hierarchy, UnitAssignment, ReportingLine, Role, RoleAssignment and AccessScope | Read-only resolver adapters; no hard-coded user IDs |
| Governance | GovernanceChange, change-type permission map, preview/apply services, maker-checker and optimistic version checks | Extend existing governance for publish/activate; no parallel framework |
| Audit and events | Existing audit service and transactional outbox | Record state-changing evidence transactionally; simulation has no side effects |
| Persistence | Django models/migrations, PostgreSQL constraints and RLS patterns | New workflow Platform Core app, immutable version enforcement and one-active-version constraint |
| API | DRF modules, permission/context mixins and OpenAPI conventions | Organisation-scoped draft, validate, simulate, history and governance endpoints |
| UI | Next.js shell, API clients, permission-aware navigation and tests | Structured editor; no BPMN canvas or free-form expressions |

## Resolver support

| Resolver | D4 position | Contract |
|---|---|---|
| unit_manager | Supported | Existing unit-assignment service, including supported ancestor fallback |
| requester_manager | Supported | Existing ReportingLine |
| role_holder | Supported, non-monetary | Existing role assignment and scope services |
| functional_lead | Supported where backed by existing services | Do not invent a new assignment source |
| authority_holder | Deferred | Reject until ADR-031 ApprovalAuthority exists |
| budget_holder | Deferred | Reject until ADR-031 ApprovalAuthority exists |

A structurally valid definition may still have a vacant or unresolved approver at simulation time. Report this separately from schema validity.

## Governance behaviour

- Extend the existing GovernanceChange mechanism for workflow publication and activation.
- Use Tier-2 maker-checker; maker and checker must differ.
- Require reason, impact preview, effective date and expected version.
- Apply immediately effective activation synchronously during checker approval.
- Leave future-effective changes approved but unapplied until an explicit apply after the effective time.
- Do not add a scheduler or worker.
- Withdrawal clears the active designation and permanently retires the version.
- Restore through a new version and the normal publication/activation flow.
- Keep state changes, audit and outbox writes in one transaction.

## Delivery sequence

1. **D4.1 — Persistence:** app registration, models, migrations, permissions, tenant/org constraints and FORCE RLS, immutable versions, one-active-version concurrency protection and tests.
2. **D4.2 — Schema:** strict versioned JSON contract, supported resolver rules, typed guard operands, transition/quorum/SLA validation and negative tests.
3. **D4.3 — Simulation:** deterministic pure evaluation over synthetic values; no writes or side effects.
4. **D4.4 — Governance/API:** extend GovernanceChange, maker-checker publication/activation, future-effective explicit apply, withdrawal/retirement and DRF endpoints.
5. **D4.5 — UI:** workflow list, structured draft editor, validation, simulation, version history and governance controls.
6. **D4.6 — Hardening:** fresh/upgrade migrations, PostgreSQL RLS and concurrency tests, full relevant checks, independent review and documentation closeout.

## Risks to keep visible

- Verify each resolver against the actual service before wiring it. Unsupported behaviour must return unresolved, never guess.
- Reuse GovernanceChange semantics, including explicit application of future-effective changes.
- Enforce version immutability and active-version uniqueness in PostgreSQL as well as the service layer.
- Test runtime-role RLS on PostgreSQL. SQLite-only tests are not sufficient.
- Preserve the current baseline and the separate D3.6b checkout.
