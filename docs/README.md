# MOVA documentation

This folder contains the architecture, technical decisions and implementation material for MOVA. The root README explains the product and current build. Project Status is the short view of what is in the repository today; Implementation Log is the detailed delivery and verification history.

## Start with

| Subject | Document |
|---|---|
| Product and engineering overview | [README](../README.md) |
| Current implementation status | [Project Status](../PROJECT_STATUS.md) |
| Delivery sequence | [Roadmap](implementation/ROADMAP.md) |
| Actual implementation and test evidence | [Implementation Log](../IMPLEMENTATION_LOG.md) |
| Current system design | [Architecture v2.1](architecture/MOVA_Enterprise_System_Architecture_v2.1.md) |
| Module scope and dependencies | [Module Catalogue](architecture/MODULE-CATALOGUE.md) |
| Accepted architecture decisions | [ADR Register](decisions/ADR-REGISTER.md) |
| D4 workflow-definition scope | [D4 Plan](implementation/D4-WORKFLOW-DEFINITIONS-PLAN.md) |
| D4 platform integration map | [D4 Implementation Map](implementation/D4-IMPLEMENTATION-MAP.md) |
| D4 scope decisions | [D4 Decisions](implementation/D4-OWNER-DECISIONS.md) |
| D4.1 persistence task | [D4.1 Build Task](implementation/D4-1-BUILD-TASK.md) |
| Windows setup | [Windows Development](operations/WINDOWS-DEVELOPMENT.md) |
| Common commands | [Command Catalogue](operations/COMMANDS.md) |
| Tenant and organisation isolation | [Tenant Isolation](security/TENANT-ISOLATION.md) |
| Test layers and release gates | [Testing Strategy](testing/STRATEGY.md) |
| Disposable validation environment | [Internal Validation](implementation/INTERNAL-VALIDATION.md) |

## How to read project status

- **Merged** means the change is in the stated repository baseline.
- **Implemented locally** means code exists in a worktree but is not in that baseline.
- **Verified** means a named check was run and its command, environment and result are recorded.
- **Planned** means the work has not been implemented.
- **Deferred** means it is deliberately left for a later increment.
- **Not verified** means the available evidence does not support a pass claim.

A plan is not implementation evidence. A passing build does not prove a feature works, and SQLite tests do not prove PostgreSQL row-level security.

## Documentation approach

The documents describe the product and engineering decisions directly. They do not use approval labels as a substitute for explaining a decision, and they do not present planned functionality as available functionality.

Architecture v2.1 is the current engineering reference. Accepted ADRs are retained as decision records; they are not rewritten to make later implementation notes read more smoothly. Historical implementation entries remain chronological. When a status changes, add a dated update rather than silently rewriting the record of what was true at the time.

Keep claims tied to code, a decision record or executed verification. Do not add invented test results, dates, deployment claims or customer use. Do not include secrets or real personal/customer data.
