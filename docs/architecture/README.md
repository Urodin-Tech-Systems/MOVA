# Architecture overview

**Status:** Current engineering overview for Architecture v2.1 and the local D4.1–D4.3 implementation. The architecture document is the authority for the target system; this page explains the current system shape and distinguishes delivered foundation from future capabilities.

## System shape

MOVA is a modular monolith. Django and Django REST Framework provide the backend, Next.js provides the web application, and PostgreSQL is the intended production system of record. The application is not being split into microservices before there is evidence that a separate service boundary is needed.

~~~text
Browser
  |
  | HTTPS / same-origin application
  v
Next.js web application
  |
  | server-side API proxy
  v
Django + Django REST Framework
  |
  +---- Platform Core
  |       Identity / tenant context
  |       Organization / structure
  |       Authorization / governance
  |       Workflow definitions (D4.1 persistence/lifecycle, D4.2 schema validation, D4.3 read-only simulation)
  |       Audit / events
  |
  +---- Business domains (phased, not all implemented)
  |
  v
PostgreSQL
  +---- Tenant and organization-scoped records
  +---- Constraints, indexes and forced row-level security
~~~

Docker Compose supports the local development environment. It is not a production hosting design or deployment approval.

## Main boundaries

**Web application.** Next.js provides the user-facing workspace and proxies approved API requests. The browser is not the authority for tenant membership, organization ownership or permission decisions.

**API and application services.** Django owns authentication/session handling, tenant and organization context, authorization, domain rules and controlled state changes. A client-supplied context value is a selector; the server verifies it against authenticated membership.

**Platform Core.** Shared identity, organization, authorization, governance, audit and workflow capabilities live here. Business domains should use the published application-service and event boundaries rather than writing another module's private tables.

**Data and tenant isolation.** PostgreSQL is the production database direction. Tenant-owned records carry tenant identity; organization-scoped records also carry organization identity. Application authorization, relational constraints and PostgreSQL RLS are complementary controls. RLS is defence in depth, not a replacement for API authorization.

## Implemented Platform Core

| Capability | Current position |
|---|---|
| Tenant and organization foundation | Implemented in the current baseline |
| Identity and session authentication | Implemented in the current baseline |
| Authorization registry and scoped assignments | Implemented in the current baseline |
| Organization profile and structure | Implemented in the current baseline |
| Unit scopes and role administration | Implemented in the current baseline |
| Delegation conversion | D3.6b S1/S2 merged; remaining D3.6b scope is not complete |
| Workflow definition persistence, schema validation and simulation | D4.1, D4.2 and D4.3 implemented locally; SQLite/functional checks and disposable PostgreSQL security checks passed |
| Workflow governance/API | D4.4 not implemented |
| Workflow editor | D4.5 not implemented |
| Workflow execution | Outside D4; not implemented |

## D4.1 data boundary

D4.1 adds two records in the `platform_core.workflow` Django app:

- `WorkflowDefinition` is the stable organisation-scoped identity, with a stable code, domain and transaction-type matcher, display fields, status and optimistic concurrency version.
- `WorkflowVersion` stores a version sequence, structured JSON configuration, lifecycle status and publication/activation/retirement evidence.

The definition and version carry tenant and organization ownership. The version also carries its definition relationship. Ownership is immutable through model guards and PostgreSQL triggers. Definition codes are unique within the tenant/organization combination; version sequence is unique within a definition; a partial unique constraint allows at most one active version per definition.

The lifecycle is represented as draft, validated, published, active and retired. Published content and publication evidence are frozen. Retired versions are terminal. PostgreSQL FORCE RLS, ownership/lifecycle triggers and the schema-version immutability guard are implemented in migrations and were exercised against a disposable PostgreSQL database as the restricted `mova_app` runtime role.

D4.2 adds a strict, versioned, deterministic and side-effect-free configuration schema and validator (`schema_version` 1), with explicit schema-version storage in migration `workflow.0004_workflow_schema_version`. Invalid configurations cannot enter `validated` through ordinary model save or `full_clean()` paths. D4.1/D4.2 do not resolve approvers at runtime, publish through GovernanceChange, expose API endpoints or execute workflows.

D4.3 adds the service-layer deterministic simulation (`platform_core.workflow.simulation`) and read-only resolver adapters (`platform_core.workflow.resolvers`). It evaluates a stored configuration against explicit synthetic transaction/requester context and an explicit `as_of`, reporting stages, groups, quorums, conditions, approver resolution, rejection/return paths and warnings/errors as structured JSON-safe data. It creates no instances, tasks, inbox records, assignments, business transactions, audit/governance records, outbox events, notifications, timers or jobs, adds no schema change or migration, and is not exposed through an API or UI. `authority_holder` and `budget_holder` remain rejected until ADR-031 ApprovalAuthority exists. Publication through GovernanceChange, API endpoints, operator UI and workflow execution remain later D4 slices or outside D4.

## Architecture decisions

Architecture v2.1 is the current engineering reference. The [ADR Register](../decisions/ADR-REGISTER.md) lists accepted decisions, including the organization, authorization, delegation and workflow decisions relevant to Platform Core.

Architecture v2.0 remains historical. It is retained for traceability and does not override v2.1 or later accepted ADRs.

## Not in the current implementation

- Workflow governance/API and operator UI (D4.4–D4.5).
- Workflow instances, approval tasks, inboxes, transaction snapshots, timers and escalation workers.
- Complete procurement, finance, inventory, assets, projects, people, travel, fleet and governance business modules.
- Production hosting, customer deployment, production monitoring and recovery qualification.
- Independent security certification or customer acceptance.

See [Module Catalogue](MODULE-CATALOGUE.md) for the target product module boundaries and [Implementation Roadmap](../implementation/ROADMAP.md) for the delivery sequence.
