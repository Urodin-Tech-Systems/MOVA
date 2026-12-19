# D4.1 — Persistence and Lifecycle Foundation

**Current position:** D4.1 has not started. This task covers D4.1 only.
**Worktree:** the current working directory is the isolated D4 worktree.

Read these documents before implementation:

- AGENTS.md
- docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md
- docs/decisions/ADR-030.md
- docs/decisions/ADR-031.md
- docs/decisions/ADR-032.md
- docs/decisions/ADR-034.md
- docs/implementation/D4-WORKFLOW-DEFINITIONS-PLAN.md
- docs/implementation/D4-OWNER-DECISIONS.md
- docs/implementation/D4-IMPLEMENTATION-MAP.md

## D4.1 scope

- Add a Platform Core Django app for workflow definitions, following existing app conventions.
- Register the app in settings and URLs only as needed for model support. Do not add D4.4 API endpoints yet.
- Add WorkflowDefinition and WorkflowVersion models with immutable tenant_id and organization_id.
- Store a stable definition code, domain/type matcher, display fields, status and concurrency metadata.
- Store version sequence, structured configuration document, lifecycle status and publication metadata.
- Enforce unique definition code per organisation and exactly one active version per definition at database level.
- Enforce published-version immutability and retired-version non-reactivation with PostgreSQL constraints/triggers following repository conventions.
- Add tenant and organisation FORCE RLS using existing context functions and policy patterns. Missing context must fail closed.
- Add only workflow.definition.read and workflow.definition.manage through the existing registry and seed/migration conventions. Management is sensitive; do not change evaluator semantics.
- Add focused model, service, migration, constraint and RLS tests.

## Not part of D4.1

- No schema validator or simulation; those belong to D4.2 and D4.3.
- No GovernanceChange extension, API endpoints or frontend UI.
- No resolver implementation.
- No workflow execution, instances, tasks, timers, reminders, workers, notifications or domain records.
- No changes to unrelated existing behaviour.

## Verification

Inspect existing models, migration, RLS and test conventions before writing code. Use the repository's Windows PowerShell development workflow. Run focused tests, migration checks and PostgreSQL runtime-role RLS tests where the validation environment is available.

If PostgreSQL validation cannot be run, record that limitation. SQLite tests are not RLS evidence.

Update root PROJECT_STATUS.md, IMPLEMENTATION_LOG.md and docs/implementation/ROADMAP.md only with work actually completed and tests actually executed. Keep D4 changes uncommitted. Do not push, create a PR, merge or deploy.

Preserve the separate D3.6b checkout and all local data. Do not spawn other agents or delegate implementation work. Stop if a material architecture or security change is required outside the agreed constraints.
