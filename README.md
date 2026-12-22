# MOVA

## Management & Operations Value Application

MOVA is an enterprise operations platform I am building through [Urodin Tech Systems (UTS)](https://github.com/Urodin-Tech-Systems). It is for organisations that need to manage requests, approvals, procurement, finance, stock, assets, projects, people and day-to-day operations without spreading the work across disconnected spreadsheets, paper files and separate systems.

I started MOVA with a practical goal: give an organisation one place to define how it is structured, who is responsible for what, how decisions are made and how resources are controlled. The platform is being built around configurable organisational rules rather than requiring a code change for every approval route, policy or operating arrangement.

The initial market is Malawi, with room for regional use. The product is intended for NGOs, companies, schools, institutions and public-sector organisations with multi-site operations. It is not a retail point-of-sale product and is separate from UTS Smart POS + Merchant Inventory Tracker.

> **Status — 20 December 2026:** MOVA is in Phase 1, building out Platform Core. The engineering foundation, identity and authorization, organisation profile, organisational structure, unit scopes and role administration, and D3.6b S1/S2 are in the current main baseline. D4.1 workflow-definition persistence/lifecycle and D4.2 typed schema/validation are implemented locally in the isolated D4 worktree and remain uncommitted. Their focused SQLite/functional checks and disposable PostgreSQL security checks passed. MOVA is not deployed, commercially launched or in production use.

## What I am building

MOVA is designed around connected organisational records and controlled lifecycles. The target platform includes:

- **Organisation and access management:** tenants, organisations, organisational structures, memberships, roles, permissions, scoped assignments and authority.
- **Workflow and configuration:** organisation-specific approval routes, typed conditions, approval groups, versioned configuration and governed publication.
- **Projects and grants:** funding sources, budgets, activities, work orders, milestones and donor reporting.
- **Procurement and supply:** requisitions, suppliers, sourcing, quotations, purchase orders, receipts, service acceptance and invoice matching.
- **Finance and accounting:** budget control, commitments, cash and bank records, advances, liquidation, payables, receivables, journals and reconciliation.
- **Resources and logistics:** inventory, stores, assets, custody, fleet, travel and logistics.
- **People and workforce:** people records, leave, timesheets and, later, payroll.
- **Governance and performance:** policy and control registers, compliance records and management reporting.

That is the product direction, not a claim that all these modules are already implemented. The current code is concentrated on Platform Core. Business domains will be added in dependency order and will use shared platform services rather than each inventing its own access, workflow and audit mechanisms.

## What is implemented

The current main baseline is **d6025ea**. D4.1 and D4.2 are separate local implementations on top of that baseline.

| Area | Current position |
|---|---|
| Engineering foundation | Django modular monolith, Next.js/TypeScript application, PostgreSQL, Docker Compose, migrations, CI and tenant-isolation controls |
| Identity and authorization | Session authentication, verified tenant/organisation context, deny-by-default permissions, roles and scoped assignments |
| Organisation profile | Organisation profile API and permission-aware interface, with audit and transactional outbox evidence |
| Organisational structure | Unit types, units, effective-dated placements, typed relationships, unit assignments and reporting lines |
| Unit scopes and role administration | Unit-scoped access, permission inheritance, sensitive boundaries, role administration and Tier-2 governance |
| Delegation | D3.6b S1/S2 conversion provenance, preparation/linkage, controlled activation and closure, merged through PRs #29 and #30 |
| Workflow definitions | D4.0 discovery/design complete. D4.1 persistence/lifecycle and D4.2 typed schema/validation implemented locally with SQLite/functional and disposable PostgreSQL security checks passed; simulation, governance/API and UI not implemented. |
| Business domains | Planned; not represented as delivered modules |

D3.6b S3–S6 remain outside the current main baseline. Separate local work in the original MOVA checkout is not part of this D4 worktree and must not be treated as merged.

## Current development focus: D4 Workflow Definitions

D4 builds the definition side of MOVA's workflow capability. It establishes organisation-scoped definitions and immutable versions before business domains begin consuming them.

D4 is being delivered in slices:

1. **D4.1 — Persistence and lifecycle foundation:** definition/version records, database constraints, lifecycle guards, tenant isolation and permissions.
2. **D4.2 — Schema and validation:** typed workflow configuration and meaningful validation errors.
3. **D4.3 — Simulation:** deterministic, side-effect-free simulation using synthetic transaction attributes.
4. **D4.4 — Governance and API:** publication and activation through the existing governance mechanism.
5. **D4.5 — Operator interface:** a structured workflow editor.
6. **D4.6 — Hardening:** security, regression and handover evidence.

D4 does **not** implement workflow execution. It does not create workflow instances, approval tasks, inboxes, transaction snapshots, timers, reminder dispatch or escalation workers. Approval is also not the same as business completion: approval does not mean that funds were paid, goods received, stock issued or an asset assigned.

D4 uses existing platform boundaries. Tenant and organisation context comes from verified memberships; authorization remains server-side; PostgreSQL RLS is defence in depth; and publication/activation will reuse GovernanceChange and Tier-2 maker-checker rather than introduce a second governance framework.

The supported resolver vocabulary is deliberately limited to services that exist today: `unit_manager`, `requester_manager`, non-monetary `role_holder` and `functional_lead` where the existing assignment model supports it. `authority_holder` and `budget_holder` remain unsupported until the ApprovalAuthority model in ADR-031 exists. An unresolved approver must be reported as unresolved; the system must not guess a person.

## Architecture and technology

MOVA starts as a modular monolith. Django and Django REST Framework provide the backend; Next.js, React and TypeScript provide the web application; PostgreSQL is the production system-of-record direction. Docker/OCI provides the development and packaging baseline, and GitHub Actions runs repository checks.

The tenant is the commercial and security boundary. Organisations sit inside tenants. The browser may request a context, but the server verifies it against the authenticated user's active memberships. Application authorization, database constraints and PostgreSQL row-level security work together. RLS is an additional boundary, not a replacement for API authorization.

The current engineering authority is [Architecture v2.1](docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md). Version 2.0 is retained as the historical baseline. The detailed module catalogue is maintained in [MODULE-CATALOGUE.md](docs/architecture/MODULE-CATALOGUE.md), and accepted decisions are listed in the [ADR register](docs/decisions/ADR-REGISTER.md).

## Verification and evidence

Verification is recorded by milestone and environment in [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md). Results from different increments must not be added together and presented as one current test total.

D4.1 and D4.2 implementer-run evidence currently includes:

- 16 focused D4.1 persistence tests and 18 D4.2 schema/validation tests passed on SQLite.
- 283 unit/integration tests passed on SQLite.
- A disposable PostgreSQL validation database (`mova_validation_d41`) was migrated and used to run 10 raw-role security tests as the restricted `mova_app` role: 7 D4.1 FORCE RLS/trigger/concurrency tests and 3 D4.2 schema-version constraint/immutability/RLS tests.
- Ruff, Django system checks and migration-drift checks passed; migration `workflow.0004_workflow_schema_version` rolled back and reapplied cleanly.

These results establish the recorded D4.1/D4.2 controls in the stated environments. The default `tests/security` invocation without PostgreSQL settings skipped 29 gated modules; skipped tests are not passes. Independent FCC QA has not been completed for D4.1 or D4.2.

See [Testing Strategy](docs/testing/STRATEGY.md) for the verification layers, [D4.1 implementation notes](docs/implementation/D4.1-PERSISTENCE-AND-LIFECYCLE.md) and [D4.2 implementation notes](docs/implementation/D4.2-TYPED-SCHEMA-AND-VALIDATION.md) for exact scope and evidence.

## Run locally

The development workflow uses Docker Compose for PostgreSQL, `uv` for Python dependencies and npm for the web application.

1. Install Docker Desktop, Python 3.13, `uv` and Node.js.
2. Copy `.env.example` to `.env` and set local-only values.
3. Follow [Windows development](docs/operations/WINDOWS-DEVELOPMENT.md).
4. Use the [command catalogue](docs/operations/COMMANDS.md) for database provisioning, migrations, seeding and application startup.

Quick start:

~~~powershell
Copy-Item .env.example .env
uv sync --extra dev
npm ci --prefix apps/web
docker compose up -d db
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 db-provision
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 migrate
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 seed
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 backend
# In a second terminal:
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 frontend
~~~

Use synthetic data and local credentials. Do not reset persistent Docker volumes or local databases as a shortcut.

## Repository layout

~~~text
apps/
  api/            Django project, Platform Core and domain applications
  web/            Next.js application
docs/
  architecture/   Current architecture and module catalogue
  decisions/      Architecture Decision Records
  implementation/ Roadmap, increment plans and implementation notes
  operations/     Windows setup and command reference
  security/       Tenant isolation and security controls
  testing/        Test strategy and verification rules
infrastructure/   Docker and PostgreSQL setup
scripts/          PowerShell and Bash development helpers
tests/            Unit, integration, security and validation tests
~~~

## Engineering principles

1. Keep the modular monolith until there is evidence and an ADR for a different boundary.
2. Treat tenant and organisation context as server-verified security facts.
3. Enforce authorization in the API; hiding a button is not access control.
4. Keep domain ownership clear. A module should not write another module's private tables.
5. Preserve history. Correct posted records through controlled reversals or adjustments, not silent edits.
6. Treat approval, commitment, receipt, payment and reconciliation as separate acts.
7. Keep configuration typed, versioned and governed.
8. Record what was actually implemented and tested. A plan, passing build or screenshot is not proof of a complete workflow.
9. Do not add product scope during implementation without documenting the reason and updating the architecture where necessary.

## Product and repository

MOVA is an independent UTS product. The repository is public so the implementation and engineering work can be reviewed. No open-source licence has been selected. Public visibility does not grant permission to reuse, redistribute or commercialise the code.
