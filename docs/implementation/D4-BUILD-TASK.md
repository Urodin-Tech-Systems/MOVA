# D4 — Implementation Scope

D4 is the Platform Core increment for workflow definitions. Discovery is complete. Implementation is divided into D4.1–D4.6 so persistence, schema, simulation, governance, UI and hardening can be tested and reviewed separately.

## Worktree

- Path: C:\Users\fortu\UTS\Projects\MOVA-d4-workflow-definitions
- Branch: feat/1.2-d4-workflow-definitions
- Base: d6025ea22a4fda225f54378fda929e10e6995a5f
- Preserve the separate D3.6b checkout at C:\Users\fortu\UTS\Projects\MOVA. Do not access or modify it.

## Scope

Implement the workflow definition plane only:

- Organisation-scoped WorkflowDefinition and immutable WorkflowVersion.
- Strict typed schema and semantic validation.
- Deterministic simulation with synthetic values only.
- Existing GovernanceChange integration for publication and activation.
- DRF endpoints and a structured Next.js operator interface.
- Tenant/organisation isolation, authorization, audit/outbox and PostgreSQL enforcement.

Use only workflow.definition.read and workflow.definition.manage. Do not change authorization evaluator semantics.

Support unit_manager, requester_manager, non-monetary role_holder and functional_lead only where existing services support them. Reject authority_holder and budget_holder until ADR-031 ApprovalAuthority is implemented.

Use typed namespaced stable-code guard operands. Do not add premature domain foreign keys.

Immediate effective activation is applied synchronously through checker approval. Future-effective activation remains approved but unapplied until explicitly applied after its effective time. No scheduler is added.

Withdrawal clears the active designation and permanently retires the version. Restoration requires a new version and normal publication/activation.

## Exclusions

Do not implement workflow instances, tasks, inbox, transaction snapshots, approval actions, timers, SLA clock execution, reminders, escalation workers, notification sends, domain transactions, arbitrary expressions, AI-generated workflows or BPMN.

Do not create a parallel governance framework or change authorization/security semantics.

## Delivery sequence

1. D4.1 persistence, constraints, migrations, permissions, FORCE RLS, immutable versions and concurrency tests.
2. D4.2 strict schema and validation.
3. D4.3 pure deterministic simulation.
4. D4.4 GovernanceChange integration and APIs.
5. D4.5 structured operator UI.
6. D4.6 hardening, independent review, defect resolution and documentation closeout.

Inspect the actual repository patterns before implementation. Run focused tests after each slice, then relevant backend/frontend checks, migration checks and PostgreSQL/RLS/concurrency tests. Record exact commands and results; do not claim checks that were not run.

## Working boundaries

- Preserve Docker volumes, local data and existing baseline files.
- Do not reset, clean, stash, overwrite or rebase the D3.6b checkout.
- Do not commit, push, create a PR, merge, release, deploy or access production as part of this work.
- Stop and document any issue that requires changing an accepted architecture or security boundary.
