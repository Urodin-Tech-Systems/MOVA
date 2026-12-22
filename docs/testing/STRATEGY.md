# MOVA testing and verification strategy

Testing is evidence for a specific behaviour in a specific environment. A green unit suite, successful build or migration check does not by itself prove that a complete business process works or that production controls are ready.

## Test layers

| Layer | Tooling | Purpose |
|---|---|---|
| Backend unit | pytest, Django | Model behaviour, validation, calculations, lifecycle transitions and permission decisions |
| Backend integration | pytest + Django test database | Application services, database constraints, transactions and API behaviour |
| PostgreSQL / RLS | pytest + psycopg against PostgreSQL | Forced RLS, runtime-role access, fail-closed context, triggers, transaction and concurrency behaviour |
| API contract | Django test client / DRF | Endpoint permissions, request/response contracts and error handling |
| Frontend | ESLint, TypeScript, Vitest and Next.js build | Source quality, types, component behaviour and production compilation |
| Browser / end-to-end | Playwright or an equivalent real-browser run | Cross-layer user journeys and permission-aware behaviour |
| Security regression | pytest, raw SQL and static checks | Cross-tenant access, privilege escalation, IDOR, lifecycle bypasses and secret exposure |
| Independent review | Separate no-edit review and re-verification | Adversarial examination of the scoped change and its evidence |

## Database evidence rules

- SQLite may support isolated unit and functional tests. It is **not** proof of PostgreSQL behaviour.
- PostgreSQL RLS tests must run against a real PostgreSQL instance as the restricted runtime role, not as a superuser or table owner.
- PostgreSQL-only migrations, triggers, partial indexes and concurrency behaviour must be exercised on PostgreSQL before claiming those controls are verified.
- A skipped security suite is not a pass.
- Migration-drift checks establish that model state and migration files agree; they do not prove that a migration applies successfully to a fresh PostgreSQL database.
- Fresh-database and upgrade-path migration checks should be recorded separately where relevant.

## D4.1 and D4.2 evidence recorded

The implementer ran the following checks on 20 December 2026 in the isolated D4 worktree. SQLite and PostgreSQL evidence are kept separate.

| Check | Result | Evidence boundary |
|---|---:|---|
| Focused D4.1 persistence tests | 16 passed | SQLite in-memory database |
| Focused D4.2 schema/validation tests | 18 passed | SQLite in-memory database |
| Backend unit/integration suite | 283 passed | SQLite functional evidence |
| Disposable PostgreSQL security tests (`test_d4_1_workflow_rls.py`, `test_d4_2_workflow_schema_constraints.py`) | 10 passed | Real PostgreSQL as restricted `mova_app`; 7 D4.1 + 3 D4.2 |
| Ruff | Passed | Static lint |
| Django system check | 0 issues | Application configuration |
| Migration drift | No changes detected | Model/migration state consistency |
| `workflow.0004_workflow_schema_version` migration | Applied, rolled back to `0003`, reapplied | Disposable PostgreSQL validation database |

The earlier D4.1 limitation (Docker Desktop unavailable, no database URLs, 28 security tests skipped) was superseded when the disposable validation environment was provisioned. The default `uv run python -m pytest tests/security -q` invocation without PostgreSQL settings still skips 29 gated modules; skipped tests are not passes.

The 7 D4.1 PostgreSQL tests cover FORCE RLS flags, tenant/organization visibility, missing-context fail-closed behaviour, cross-tenant/cross-organization `WITH CHECK` rejection, ownership protection, published immutability, retired terminality, deletion protection, uniqueness and concurrent activation with exactly one winner. The 4 D4.2 PostgreSQL tests cover schema-version column/RLS isolation, positive/required schema-version constraints, schema-version immutability after publication, activation and retirement, and creation-time ownership/draft-only insert triggers from migration `0005`.

No Docker volumes or local development data were reset. The disposable validation database `mova_validation_d41` was the only PostgreSQL target used. Independent FCC QA has not been performed for D4.1, D4.2 or D4.3.

## Remaining verification follow-ups (updated after D4.3)

1. Run the complete migration chain against a brand-new disposable PostgreSQL database as migrator role (D4.2 verification covered applying/rolling back/reapplying `0004` on the disposable database, not a fresh empty-to-head run).
2. Run independent no-edit QA and re-verification as a separate activity; do not attribute implementer results to the reviewer.
3. D4.4–D4.6 (governance/API, UI, hardening) remain planned and have no implementation evidence yet.

## General release-blocking invariants

1. Missing tenant or required organization context denies access.
2. One tenant cannot read or change another tenant's records.
3. Context does not leak between reused database connections.
4. Application authorization and PostgreSQL RLS both enforce their respective boundaries.
5. Sensitive lifecycle transitions cannot be bypassed by direct database writes.
6. No unresolved critical/high security finding is treated as accepted without a recorded risk decision.
7. Test and release claims describe the exact code baseline and environment that were tested.

## Evidence and reporting

Record actual commands and results in `IMPLEMENTATION_LOG.md`. Keep milestone totals separate; do not add results from different branches, dates or environments into one headline number.

A review report must distinguish checks it executed from evidence it inspected. A browser screenshot is evidence of the displayed state, not proof of backend authorization. A design document is not proof of implementation. A migration file is not proof that the migration has run successfully on PostgreSQL.


### D4.1/D4.2 follow-up verification

The corrected local suite currently records **290 passed** across unit and integration tests. The combined PostgreSQL D4.1/D4.2 security run records **11 passed** against the disposable validation database, including direct insert-trigger tests with tenant/organization context. Ruff, Django system checks, migration-drift checks and git diff --check pass. A fresh empty-database migration-chain run and independent FCC QA are still required before merge.


### D4.3 deterministic simulation evidence (20 December 2026)

The implementer ran the following checks in the isolated D4 worktree. SQLite and PostgreSQL evidence are kept separate. D4.3 adds no migration or schema change.

| Check | Result | Evidence boundary |
|---|---:|---|
| Focused D4.3 simulation tests (`tests/integration/test_d4_3_workflow_simulation.py`) | 25 passed | SQLite in-memory database |
| Combined focused D4.1–D4.3 tests | 66 passed | SQLite in-memory database (41 D4.1/D4.2 + 25 D4.3) |
| Backend unit/integration suite (`tests/unit tests/integration`) | 315 passed | SQLite functional evidence only |
| Gated PostgreSQL security suite (`tests/security/test_d4_1_workflow_rls.py`, `tests/security/test_d4_2_workflow_schema_constraints.py`) | 11 passed | Real PostgreSQL as restricted `mova_app` against disposable `mova_validation_d41`; 7 D4.1 + 4 D4.2 |
| Ruff | Passed | Static lint |
| Django system check | 0 issues | Application configuration |
| Migration drift | No changes detected | Model/migration state consistency |
| `git diff --check` | No whitespace errors (CRLF warnings only) | Working tree hygiene |

The 25 D4.3 tests cover sequential and parallel evaluation, all four quorum types, stage/group conditions, rejection/return/resubmission paths, resolver success/failure and edge rules (effective dates, solid reporting lines, role status/scope, unit-manager tiers/ancestor fallback/ambiguity), deferred/unsupported resolvers, invalid configuration with zero database queries, missing/invalid/mismatched context, tenant/organisation isolation, deterministic repeated output, input immutability, SELECT-only query capture with unchanged record counts, and structured warning/error/JSON output.

D4.3 simulation tests ran on SQLite only; they are not PostgreSQL RLS evidence. The PostgreSQL run re-confirms the existing D4.1/D4.2 workflow RLS, constraint and trigger suite because D4.3 introduces no database change.

Updated follow-ups:

1. Fresh empty-database full migration-chain verification remains outstanding because the configured validation migrator role lacks `CREATEDB` permission.
2. Independent no-edit FCC QA and re-verification remain outstanding for D4.1, D4.2 and D4.3; do not attribute implementer results to an independent reviewer.
3. D4.4–D4.6 (governance/API, operator UI, hardening) remain planned and have no implementation evidence yet.
