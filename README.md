# MOVA
## Management & Operations Value Application

MOVA is an enterprise operations, resource-control and management platform developed by Urodin Tech Systems (UTS). It connects organizational decisions, commitments, physical resources, money, people, evidence and outcomes through configurable, integrated business processes.

This repository is at **Phase 1, Increment 1.1** (platform core: identity,
tenant context and authorization), verified locally and in remote CI on
commit `7318053`. It contains the platform skeleton, tenant-isolation
foundation and quality gates; business domains are not implemented yet.

## Authoritative Architecture

`docs/architecture/MOVA_Enterprise_System_Architecture_v2.0.md` (Version 2.0, approved 04 December 2026).

The original `.docx` and the UTS Product Portfolio PDF are not present in this workspace. The Markdown architecture is the working engineering authority.

## Technology Baseline

- Frontend: Next.js, React, TypeScript, Tailwind CSS
- Backend: Python, Django, Django REST Framework
- Database: PostgreSQL
- Tenant isolation: application authorization, database constraints and PostgreSQL RLS
- Runtime: Docker/OCI containers
- CI/CD: GitHub Actions
- Testing: pytest, Django/DRF API tests, frontend checks, Playwright (later)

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
Frontend: `http://localhost:3000`.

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
