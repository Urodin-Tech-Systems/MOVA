# MOVA documentation

This documentation serves people evaluating the product and engineering work, developers working in the repository, and operators who need to understand how the local system is configured and verified. It separates the current implementation from the target product, accepted decisions and work that remains planned.

**Current main baseline:** `d6025ea` (20 December 2026).
**Current development worktree:** `feat/1.2-d4-workflow-definitions`, with D4.1 and D4.2 implemented locally and uncommitted (SQLite/functional and disposable PostgreSQL security checks passed).
**Release position:** not deployed, not released and not in production use.

## Start here

| If you areâ€¦ | Read this |
|---|---|
| A recruiter, technical reviewer or collaborator | [Root README](../README.md), then [Project Status](../PROJECT_STATUS.md) and the [Implementation Log](../IMPLEMENTATION_LOG.md) |
| New to MOVA | [Root README](../README.md), [Module Catalogue](architecture/MODULE-CATALOGUE.md) and [Architecture](architecture/README.md) |
| Setting up the project | [Windows development](operations/WINDOWS-DEVELOPMENT.md) and [Command Catalogue](operations/COMMANDS.md) |
| Working on architecture | [Architecture overview](architecture/README.md), [Architecture v2.1](architecture/MOVA_Enterprise_System_Architecture_v2.1.md) and the numbered ADRs |
| Working on D4 | [D4 plan](implementation/D4-WORKFLOW-DEFINITIONS-PLAN.md), [implementation map](implementation/D4-IMPLEMENTATION-MAP.md), [D4.1 implementation notes](implementation/D4.1-PERSISTENCE-AND-LIFECYCLE.md), [D4.2 implementation notes](implementation/D4.2-TYPED-SCHEMA-AND-VALIDATION.md) and the [D4.1 build task](implementation/D4-1-BUILD-TASK.md) |
| Reviewing security | [Tenant isolation](security/TENANT-ISOLATION.md) |
| Checking test evidence | [Testing Strategy](testing/STRATEGY.md) and [Implementation Log](../IMPLEMENTATION_LOG.md) |

## Documentation structure

- [Architecture](architecture/README.md) â€” system boundaries, current engineering reference and module catalogue.
- [Decisions](decisions/README.md) â€” accepted ADRs and their relationship to the current architecture.
- [Implementation](implementation/ROADMAP.md) â€” delivery sequence, increment plans, implementation notes and dated evidence.
- [Operations](operations/README.md) â€” workstation setup, common commands and safe local operation.
- [Security](security/TENANT-ISOLATION.md) â€” identity-derived context, authorization, PostgreSQL RLS and verification boundaries.
- [Testing](testing/STRATEGY.md) â€” test layers, required environments and evidence rules.

## How to read status

- **Merged** â€” included in the stated repository baseline.
- **Implemented locally** â€” code exists in a local worktree but is not part of that baseline.
- **Verified** â€” a named check was executed in the stated environment and the result is recorded.
- **Planned** â€” described in the architecture or roadmap but not implemented.
- **Deferred** â€” deliberately left for a later increment.
- **Not verified** â€” the available evidence does not support a pass claim.
- **Blocked** â€” a known dependency prevents the required work or verification.

A plan is not implementation evidence. A passing unit test does not prove a complete workflow. SQLite tests do not prove PostgreSQL row-level security or trigger behaviour. A successful build does not establish production readiness.

## Documentation maintenance

Keep one current source of truth for each subject. When a code change affects an API, database schema, role, permission, environment variable, integration, deployment or operator workflow, update the relevant technical document in the same delivery.

Architecture v2.1 is the current engineering reference. Accepted ADRs remain the record of material decisions; do not silently rewrite them to make later implementation notes read more smoothly. Historical implementation entries remain chronological. When the status changes, add a dated update rather than rewriting what was true at the time.

Use direct language and explain the engineering reason where it helps a reader understand a decision. Avoid approval labels as a substitute for explaining the decision. Keep planned, implemented, tested, reviewed, merged and released as separate claims.

Every verification claim should identify its scope, environment and result. Do not add invented test results, dates, deployment claims or customer use. Never include credentials, access tokens, private keys, customer records or unredacted operational logs.
