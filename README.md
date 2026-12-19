# MOVA

## Management & Operations Value Application

MOVA is an enterprise operations platform I am building through [Urodin Tech Systems (UTS)](https://github.com/Urodin-Tech-Systems). It is intended for organisations that need to manage requests, approvals, procurement, finance, stock, assets, projects, people and day-to-day operations without spreading the work across disconnected spreadsheets, paper files and separate systems.

I started MOVA with a practical goal: give an organisation one place to define how it is structured, who is responsible for what, how decisions are made and how resources are controlled. The system should be configurable around the organisation rather than requiring a code change for every policy, approval route or operating arrangement.

The initial market is Malawi, with room to support organisations operating across the region. The product is being developed for NGOs, companies, schools, institutions and public-sector organisations with multi-site operations. It is not a retail point-of-sale product and is separate from UTS Smart POS + Merchant Inventory Tracker.

> **Status — 19 December 2026:** MOVA is in Phase 1, building out Platform Core. The foundation, organisation profile, organisational structure and unit-scope/role-administration increments are merged into main. D3.6b S1 and S2 are also merged. D4 workflow-definition discovery and design are complete; D4.1 persistence work has not started. MOVA is not deployed, commercially launched or in production use.

## What I am building

MOVA is designed around connected organisational records and controlled lifecycles. The intended platform includes:

- **Organisation and access management:** tenants, organisations, organisational structures, memberships, roles, permissions, scoped assignments and authority.
- **Workflow and configuration:** organisation-specific approval routes, typed conditions, approval groups, versioned configuration and governed publication.
- **Projects and grants:** funding sources, budgets, activities, work orders, milestones and donor reporting.
- **Procurement and supply:** requisitions, suppliers, sourcing, quotations, purchase orders, receipts, service acceptance and invoice matching.
- **Finance and accounting:** budget control, commitments, cash and bank records, advances, liquidation, payables, receivables, journals and reconciliation.
- **Resources and logistics:** inventory, stores, assets, custody, fleet, travel and logistics.
- **People and workforce:** people records, leave, timesheets and, later, payroll.
- **Governance and performance:** policy and control registers, compliance records and management reporting.

That is the product direction, not a claim that all these modules are already implemented. The current code is concentrated on Platform Core. The business domains will be added in dependency order and will use the shared platform services rather than each inventing its own access, workflow and audit mechanisms.

## What is implemented

The current main baseline is **d6025ea**.

| Area | Current position |
|---|---|
| Engineering foundation | Django modular monolith, Next.js application, PostgreSQL, Docker Compose, migrations, CI and tenant-isolation controls |
| Identity and authorization | Session authentication, verified tenant/organisation context, deny-by-default permissions, roles and scoped assignments |
| Organisation profile | Organisation profile API and permission-aware interface, with audit and transactional outbox evidence |
| Organisational structure (D1) | Unit types, units, effective-dated placements, typed relationships, unit assignments and reporting lines |
| Unit scopes and role administration (D2) | Unit-scoped access, permission inheritance, sensitive boundaries, role administration and Tier-2 governance |
| Delegation work (D3.6b S1/S2) | Conversion provenance, preparation/linkage, controlled activation and closure of legacy delegation records; merged through PRs #29 and #30 |
| Workflow definitions (D4) | Discovery and implementation mapping complete. Persistence, validation, simulation, governance integration and UI are not yet implemented. |

D3.6b S3 work exists separately in the preserved local checkout. It is not part of the current main baseline or this D4 worktree. Its uncommitted files and database work must remain separate until that work is reviewed and an integration plan is agreed.

## Current development focus: D4 Workflow Definitions

D4 adds the definition side of the workflow capability described in Architecture v2.1 and ADR-032. It covers organisation-scoped definitions, immutable versions, typed stages and routing rules, validation, synthetic-data simulation, and governed publication and activation.

D4 does **not** implement workflow execution. There are no workflow instances, approval tasks, inbox, transaction snapshots, timers, reminder dispatch or escalation workers in this increment. The durable-worker decision in ADR-020 remains relevant to execution timers and escalation, not to defining workflows.

The D4 design uses the existing platform:

- Tenant and organisation context comes from verified memberships.
- Existing permissions and authorization services remain the security boundary.
- Existing GovernanceChange and Tier-2 maker-checker controls are extended for publication and activation.
- Audit and outbox records follow existing transaction patterns.
- PostgreSQL constraints and FORCE RLS protect workflow records.
- The operator interface is a structured editor, not a BPMN canvas or free-form expression builder.

The supported resolver vocabulary is deliberately limited to services that exist today: **unit_manager**, **requester_manager**, non-monetary **role_holder** and **functional_lead**. **authority_holder** and **budget_holder** remain unsupported until the ApprovalAuthority model in ADR-031 is implemented. A vacant or unresolved approver must be reported as unresolved; the system must not guess a person.

## Architecture and technology

MOVA starts as a modular monolith. Django and Django REST Framework provide the backend; Next.js, React and TypeScript provide the web application; PostgreSQL is the system of record. Docker/OCI provides the development and packaging baseline, and GitHub Actions runs the repository checks.

The tenant is the commercial and security boundary. Organisations sit inside tenants. The browser may request a context, but the server verifies it against the authenticated user's active memberships. Application authorization, database constraints and PostgreSQL row-level security work together; RLS is an additional boundary, not a replacement for API authorization.

The current engineering authority is [Architecture v2.1](docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md). Version 2.0 is retained as the historical baseline. The detailed module catalogue is maintained separately in [MODULE-CATALOGUE.md](docs/architecture/MODULE-CATALOGUE.md), and accepted decisions are listed in the [ADR register](docs/decisions/ADR-REGISTER.md).

## Verification

Verification is recorded by milestone and environment in [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md). Results from different increments should not be added together and presented as one current test total.

Examples of recorded evidence include:

- D1: 97 backend unit/integration tests, 20 PostgreSQL RLS/security tests plus a separate concurrent-move test, and 37 frontend tests passed; lint, typecheck, build and browser checks passed.
- D2: 121 backend unit/integration tests and 28 PostgreSQL RLS tests passed; 41 frontend tests passed; lint, typecheck and production build passed.
- D3.6b S2: 249 backend tests passed with 27 skipped, 14 PostgreSQL security tests passed, and 45 frontend tests passed; Ruff, Django checks, migration-drift checks, lint, typecheck and build passed. The scoped independent review and its evidence boundaries are recorded in the implementation log.

These are milestone results, not proof of production readiness. MOVA has not been deployed or released.

## Run locally

The development workflow uses Docker Compose for PostgreSQL, uv for Python dependencies and npm for the web application.

1. Install Docker Desktop, Python 3.13, uv and Node.js.
2. Copy .env.example to .env and set local-only values.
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
  testing/        Test strategy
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

MOVA is an independent UTS product. It does not share a product identity or scope with UTS Smart POS + Merchant Inventory Tracker.

The repository is public so the implementation and engineering work can be reviewed. No open-source licence has been selected. Public visibility does not grant permission to reuse, redistribute or commercialise the code.
