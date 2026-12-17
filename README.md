# MOVA
## Management & Operations Value Application

MOVA is being developed by Urodin Tech Systems (UTS) as an configurable enterprise
operations platform connecting people, organisational authority, projects,
procurement, resources, finance, workflows, evidence and management
information. The problem it addresses is
fragmented administration: organizations typically track requests,
approvals, stock, money and assets across spreadsheets, paper records and
disconnected tools, which makes accountability and auditability hard. MOVA
is intended to bring those records into one configurable system where
decisions, commitments, resources and outcomes can be traced.

The intended users are administrators and operational staff in
organizations that manage purchasing, stores, internal resources and
approvals — not retail point-of-sale customers. MOVA is a development
project, not a released product: there are no production users or
deployments yet, and the business domains (procurement, finance, assets)
are planned phases rather than finished features.

## Current status

The repository is at **Phase 1, Increment 1.2-D2** (implemented and
verified locally 2026-12-14 on branch `feat/1.2-d2-unit-scopes-role-admin`;
delivery to `main` via pull request pending required CI at the time of
writing). D1 merged to `main` via PR #17 (merge commit `ea3dd7e`).
Nothing is deployed or released.

Implemented and locally verified so far:

- Platform foundation: Django modular monolith, PostgreSQL with
  tenant-scoped row-level security, and CI quality gates.
- Identity and authorization: session authentication, server-verified
  tenant/organization context, and a deny-by-default permission system
  with roles and scoped assignments.
- Application shell: authenticated Next.js interface with
  permission-aware navigation and organization context switching.
- Organization Profile Management (Slice C): editable organization
  identity, contact, address, localization and financial-configuration
  fields behind `GET`/`PATCH /api/v1/organization/profile`, enforced by
  `organization.read` / `organization.update` permissions, with audit
  history and transactional outbox events for actual changes.
- Organisational Structure Foundation (Increment 1.2-D1): configurable
  unit types and units under a designated organization root,
  effective-dated placements with cycle-safe, concurrency-locked moves
  that preserve history, typed non-structural relationships,
  `Site.home_unit` backfilled idempotently from existing Sites,
  effective-dated unit assignments and reporting lines (reporting lines
  never grant permissions), all behind new
  `organization.structure.*` / `organization.unit_assignment.*`
  permissions with PostgreSQL row-level security, audit and outbox
  events, plus a permission-aware structure tree/assignment interface.

- Unit Scopes + Role Administration (Increment 1.2-D2): generalised unit
  `AccessScope` kind with exactly-one-target constraints, Tier-3
  per-permission inheritance (`none`/`read`/`manage` from the platform
  registry), versioned sensitive boundaries blocking inherited sensitive
  reach, organisation role administration with Tier-2 maker-checker
  governance for sensitive changes (immediate revocation/narrowing),
  read-only effective-access inspection (legacy ADR-030 delegation grants
  tagged, redesign deferred to D3), PostgreSQL RLS, audit/outbox, and a
  permission-aware roles UI with real-browser verification.

Planned (architecture v2.1):
approval authority/safe delegation (next, D3), workflow definitions,
then Projects & Grants, Procurement, Inventory, Finance foundations,
People/Leave, Timesheets & Effort Allocation, Travel/Fleet/Assets, and
Payroll as a future domain; plus offline synchronization and reporting.
See `docs/architecture/MODULE-CATALOGUE.md` for the module catalogue. See
`docs/implementation/ROADMAP.md` for the phased plan.

Verification performed for D1 (locally): 97 backend
unit/integration tests, 20 PostgreSQL RLS/security tests plus a
genuinely concurrent opposing-moves test against the real service on
PostgreSQL, 37 frontend tests, frontend lint/typecheck/production
build, Ruff, Django and migration-drift checks, OpenAPI validation,
and real-Chrome browser verification of the running application
(create/edit/move units, validation errors, assignments, reporting
lines, persistence after reload, and read-only permission denial;
genuine screenshots under `docs/implementation/screenshots/`).

Verification performed for Slice C: locally, 72 backend
unit/integration tests, 13 PostgreSQL RLS tests against the real
database roles, 29 frontend tests, frontend lint/typecheck/production
build, Ruff, Django checks, migration consistency, OpenAPI validation,
and a clean-database migration run. Remotely, PR #13 required checks
(Backend lint/migrations/tests/RLS and Frontend lint/typecheck/build)
passed on GitHub Actions, as did the advisory Dependency audit and
Secret scan (see `IMPLEMENTATION_LOG.md`). Post-merge, the running
local application was inspected in a browser (login, authenticated
dashboard, organization profile view/edit) and genuine screenshots
were captured under `docs/implementation/screenshots/`.

## Authoritative Architecture

`docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md` (Version 2.1, 13 December 2026; supersedes v2.0 where stated - v2.0 preserved unchanged as historical baseline).

The original `.docx` and the UTS Product Portfolio PDF are not present in this workspace. The Markdown architecture is the working engineering authority.

## Technology Baseline

- Frontend: Next.js, React, TypeScript, Tailwind CSS
- Backend: Python, Django, Django REST Framework
- Database: PostgreSQL
- Tenant isolation: application authorization, database constraints and PostgreSQL RLS
- Runtime: Docker/OCI containers
- CI/CD: GitHub Actions
- Testing: pytest (unit, integration and PostgreSQL security suites), Vitest frontend tests

## Architecture in brief

MOVA starts as a modular monolith: one Django application with clearly
separated platform-core modules (tenants, organizations, identity,
authorization, audit, events) and a Next.js frontend. A tenant is the
commercial and security boundary; organizations live inside a tenant and
carry their own profile and memberships. The active tenant and
organization for a request are always derived on the server from the
authenticated user's memberships — the browser can request a context,
but the server only accepts memberships it can verify. PostgreSQL
row-level security is used as defence in depth on top of application
authorization, not instead of it. The full approved design is in
`docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md`, with the
module catalogue in `docs/architecture/MODULE-CATALOGUE.md` and decisions
ADR-028 to ADR-036 in `docs/decisions/`.

## Repository Structure

```
apps/
  api/            Django project, platform core and domain modules
  web/            Next.js application shell
infrastructure/
  docker/         Container and PostgreSQL role provisioning
scripts/
  powershell/     Windows-first development commands
  bash/           Linux/WSL compatibility commands
tests/
  unit/           Fast unit tests
  integration/    Database/integration tests
  e2e/            Browser end-to-end tests (later)
  security/       Tenant-isolation and security tests
docs/
  architecture/   Approved architecture
  decisions/      Architecture Decision Records
  implementation/ Roadmap and phase plans
  operations/     Setup, commands, database and deployment operations
  security/       Tenant isolation, secrets, audit and security testing
  testing/        Test strategy and evidence
```

## Development

See `docs/operations/WINDOWS-DEVELOPMENT.md` and `docs/operations/COMMANDS.md`.

Quick start (after installing Docker Desktop, Python 3.13, uv and Node.js):

```powershell
Copy-Item .env.example .env
# replace placeholders in .env with distinct local-only values
uv sync --extra dev
npm ci --prefix apps/web
docker compose up -d db
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 db-provision
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 migrate
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 seed
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 backend
# in a second terminal
powershell -ExecutionPolicy Bypass -File scripts/powershell/mova.ps1 frontend
```

Backend health: `http://localhost:8000/api/v1/health/live` and `/api/v1/health/ready`.
Frontend: `http://localhost:3000`. After signing in, the organization
profile is available at `/organization` when the user's role grants
`organization.read`.

Useful documentation:

- `PROJECT_STATUS.md` — what is implemented, verified, planned or blocked.
- `IMPLEMENTATION_LOG.md` — dated record of work and actual test evidence.
- `docs/implementation/ROADMAP.md` — phased delivery plan.
- `docs/operations/COMMANDS.md` — day-to-day commands.
- `docs/security/TENANT-ISOLATION.md` — how tenant isolation is enforced and tested.

## Architectural Rules

1. Begin with a modular monolith; no microservices without an approved ADR.
2. Centralized multi-tenant SaaS is the default; preserve dedicated, customer-hosted and hybrid support.
3. Tenant isolation is a first-class security property and is release-blocking.
4. Offline operations require durable synchronization and domain-specific conflict handling.
5. Never use last-write-wins for financial records, approvals, stock balances or asset custody.
6. Posted financial entries are immutable and corrected through reversals.
7. Organization configuration must not require source-code changes for ordinary policies and workflows.
8. Preserve audit history and historical configuration snapshots.
9. Do not expand product scope reactively during implementation.

## Product Boundary

MOVA is independent of the UTS Smart POS + Merchant Inventory Tracker and other UTS products. MOVA manages organizational purchasing, stores, internal stock and resources. Retail till/POS checkout is outside its scope.

## Governance

The approved architecture takes precedence over assumptions, generated code and undocumented implementation choices. Material deviations require an ADR and product-owner approval. See `AGENTS.md`, `PROJECT_STATUS.md`, `IMPLEMENTATION_LOG.md` and `docs/`.

