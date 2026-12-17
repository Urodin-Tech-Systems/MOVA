# MOVA Engineering Instructions

You are working on MOVA (Management & Operations Value Application), a Urodin Tech Systems enterprise product.

## Authority

The authoritative engineering specification is:

`docs/architecture/MOVA_Enterprise_System_Architecture_v2.1.md` (v2.0 preserved as historical baseline; the Markdown v2.1 is the working authority)

Read it before making architectural or implementation decisions. Do not substitute assumptions or generic architecture preferences for approved decisions.

The original Architecture `.docx` and the UTS Product Portfolio PDF were not present in this workspace. The Markdown architecture is the working authority. Do not claim to have reviewed documents that are absent.

## Product Separation

MOVA is independent of UTS OpsPilot and all other UTS products. Do not import their code, scope, product assumptions or repository structure without explicit approval. OpsPilot is a read-only reference for Windows-first workflow conventions only.

## Technology Stack

- Frontend: Next.js, React, TypeScript, Tailwind CSS (PWA-ready).
- Backend: Python, Django, Django REST Framework.
- Database: PostgreSQL.
- Cache/tasks: Redis and durable workers when justified (not in Foundation 0.1).
- Deployment: Docker/OCI containers; Ubuntu/Linux production target.

## Windows-First Development

- Primary environment: Windows 11, PowerShell, OpenCode in the Windows workspace.
- Docker Desktop provides Linux containers and local services.
- WSL2 Ubuntu is a supporting environment for Linux compatibility testing.
- Production targets Ubuntu/Linux. Do not introduce Windows-only assumptions (paths, permissions, line endings, shell behaviour) into production code.
- Never relocate the project into WSL without approval.

## Mandatory Engineering Constraints

- Modular monolith initially; no microservices without an approved ADR.
- Tenant is the commercial and security boundary; organizations live inside a tenant.
- Every tenant-owned record carries an immutable `tenant_id`; organization-scoped records also carry `organization_id`.
- Tenant isolation uses application authorization, database constraints and PostgreSQL RLS together. RLS is defence in depth, not a replacement for authentication or service authorization.
- Tenant context is derived only from verified identity and membership, never from client-supplied values.
- Deny by default. Enforce permissions on API commands, exports, downloads, jobs and synchronization.
- Posted financial and stock events are immutable; corrections use reversals or adjustments.
- Configuration is versioned; historical transactions retain their snapshots.
- Offline-safe command envelopes (client ID, idempotency key, device ID, expected version) must not be precluded.
- Never use last-write-wins for money, approvals, stock balances or asset custody.

## Working Protocol

### PLAN
Inspect, research, interpret requirements, identify risks, design sequences and prepare technical plans. Do not modify files.

### BUILD
Implement only an approved and clearly scoped plan. Preserve existing work and follow the architecture. Each BUILD task defines scope, permitted files, expected changes, commands, tests, acceptance criteria, Git boundaries and prohibited operations.

### Independent validation (Internal Validation track)
Standard delivery process for MOVA slices:

**Plan → Build → Implementer tests → Independent FCC QA → Defect resolution → Independent re-verification → Review → Commit → PR → CI → Merge.**

- For substantial features the implementation agent should autonomously assign an independent FCC tester where supported, with environment setup instructions, scenario definitions, expected outcomes, test commands and a no-edit mandate.
- The disposable validation environment and scenario runner live in `docs/implementation/INTERNAL-VALIDATION.md` (`validation_env up|reset|down|status`; never production).
- The tester must report independently (commands, environment, pass/fail, defects, unverified areas). Do not treat the implementer's test results as independent QA evidence.
- If a tester agent cannot be spawned, the implementation report must state that clearly and a separate verification pass performed instead.
- Genuine defects found by the tester are resolved and independently re-verified before commit/merge.

## Decision Control

Document material technical decisions in `docs/decisions/`. An architecture deviation requires an ADR and approval before implementation. The accepted ADRs in Architecture v2.0 remain authoritative.

## Tool Permissions and Safety

Routine, project-scoped development commands are authorised (PowerShell, WSL, Docker, Git, Python/uv, Node/npm, testing/linting tools). Explicit approval is still required before destructive or external operations: deleting valuable data, modifying unrelated UTS projects, machine-wide configuration, installing system dependencies, production infrastructure, deployment, publishing a repository, exposing secrets, or changing accepted architecture decisions.

## Security

- Never commit secrets, `.env` files, credentials, tokens or database passwords.
- Use `.env.example` with placeholders only.
- Validate external input; use parameterised SQL.
- Maintain audit trails for privileged actions.
- Require tests for authentication, authorization and tenant isolation.
- Do not use real client or patient data in development or demos.

## Testing

- Backend unit, integration and database/RLS tests.
- Frontend lint, typecheck and build checks.
- Tenant-isolation and security invariants are release-blocking.
- Never claim a test passed unless it was executed. Record actual results in `IMPLEMENTATION_LOG.md`.
- SQLite may support isolated unit tests only; it is not proof of PostgreSQL/RLS behaviour.

## Documentation

After each milestone update `PROJECT_STATUS.md`, `IMPLEMENTATION_LOG.md`, relevant docs and command references. Distinguish clearly between: Implemented, Tested and verified, Partially implemented, Planned, Blocked.

## Git Conventions

- Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `ci:`).
- Short-lived branches; `main` is protected in the remote.
- Never force-push. Never commit failed or unreviewed work just to create a milestone.
- The target remote (`Urodin-Tech-Systems/MOVA`) is intentionally **public** by owner decision (established project decision, followed for PRs #19-#27 and confirmed again 2026-12-15 for the D3.6b S0 PR). Routine pushes to this remote are therefore approved; never commit secrets, credentials, `.env` files, production exports, or real client/patient data.

