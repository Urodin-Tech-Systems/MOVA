# MOVA Documentation

Entry point for MOVA engineering, architecture, security, operations and testing documentation.

## Status vocabulary

Use explicit labels so a claim can be audited:

- **IMPLEMENTED** — code exists.
- **TESTED / VERIFIED** — a named command was executed and its result recorded in `IMPLEMENTATION_LOG.md` for a stated commit/environment/date.
- **PARTIAL** — some scope exists; the rest is missing.
- **PROPOSED** — planned, not implemented.
- **BLOCKED** — cannot proceed without an external decision or fix.
- **NOT IMPLEMENTED / NOT VERIFIED** — explicitly absent.

A build passing does not prove a feature works. A test passing does not prove security acceptance.

## Index

| Document | Purpose |
|---|---|
| [`architecture/MOVA_Enterprise_System_Architecture_v2.1.md`](architecture/MOVA_Enterprise_System_Architecture_v2.1.md) | Current authoritative architecture (v2.0 preserved as historical baseline) |
| [`architecture/MODULE-CATALOGUE.md`](architecture/MODULE-CATALOGUE.md) | Module catalogue, entitlements and activation (ADR-035/036) |
| [`decisions/ADR-REGISTER.md`](decisions/ADR-REGISTER.md) | Accepted and open architecture decisions |
| [`implementation/ROADMAP.md`](implementation/ROADMAP.md) | Phase roadmap |
| [`operations/WINDOWS-DEVELOPMENT.md`](operations/WINDOWS-DEVELOPMENT.md) | Windows-first setup |
| [`operations/COMMANDS.md`](operations/COMMANDS.md) | Command catalogue |
| [`security/TENANT-ISOLATION.md`](security/TENANT-ISOLATION.md) | Tenant isolation design and evidence |
| [`testing/STRATEGY.md`](testing/STRATEGY.md) | Test layers and release gates |

## Rules

1. One status authority per claim.
2. Separate current state from target state.
3. Record contradictions; do not erase history.
4. No invented evidence, commands, dates or approvals.
5. No secrets or real customer data in documentation.
6. Cross-link documentation when behaviour, schema, roles, permissions, migrations or operations change.
