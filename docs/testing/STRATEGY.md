# MOVA Testing Strategy

## Layers

| Layer | Tooling | Purpose |
|---|---|---|
| Backend unit | pytest, Django | Calculations, validators, transitions, permission decisions |
| Backend integration | pytest + PostgreSQL | Transactions, constraints, outbox, storage, API |
| Database / RLS | pytest + psycopg (real PostgreSQL) | Tenant isolation, fail-closed context, pool safety |
| API contract | Django test client / DRF | Versioned endpoints, error envelope, idempotency |
| Frontend | ESLint, TypeScript, build | Source, typing and production build |
| Frontend component | (later) | Component behaviour |
| End-to-end | Playwright (later) | Cross-module lifecycles |
| Security regression | pytest + static checks | Cross-tenant access, escalation, IDOR, secrets |

## Rules

- SQLite may support isolated unit tests only; it is **not** proof of PostgreSQL or RLS behaviour.
- RLS tests must connect as the non-owner runtime role.
- CI must fail if the tenant-isolation suite is skipped.
- A passing build is not proof that a feature works.
- Record actual commands and results in `IMPLEMENTATION_LOG.md`.

## Release-blocking invariants

1. Missing tenant context denies access.
2. Tenant A cannot read, update or delete Tenant B data.
3. Tenant context does not leak between reused connections.
4. Application authorization and RLS both enforce the boundary.
5. No unresolved critical/high security finding without accepted risk.
