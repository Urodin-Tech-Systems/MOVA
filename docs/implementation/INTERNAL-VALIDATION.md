# MOVA Internal Validation (v0.1)

Internal engineering/QA capability only — not a customer-facing module
and not an AI-agent product feature. It gives an implementation agent
and an independent FCC tester a repeatable disposable environment with
realistic authorization scenarios.

## Lifecycle

```powershell
$env:MOVA_VALIDATION_ENV = "1"
uv run python apps/api/manage.py validation_env up
uv run python apps/api/manage.py validation_env status
uv run python apps/api/manage.py validation_env reset
uv run python apps/api/manage.py validation_env down
```

- `up` creates the dedicated disposable database `mova_validation`
  (override `MOVA_VALIDATION_DB_NAME=mova_validation_<suffix>` only),
  applies migrations as the schema owner, and seeds scenario v1.
- `reset` drops and recreates only that verified disposable database,
  then migrates and reseeds deterministically.
- `down` drops only that database. `status` reports existence and
  seeded tenant/user counts without printing credentials.
- Guards: explicit `MOVA_VALIDATION_ENV=1` marker required; database
  name must match `mova_validation[_suffix]` (never the development
  `mova` database or production-like names); host must be local
  (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`, `postgres`,
  `db`); `APP_ENV=prod|production` refused. Creation uses
  `MIGRATION_DATABASE_URL`, or `MOVA_VALIDATION_ADMIN_DATABASE_URL`
  when the migrator lacks CREATEDB. Never run against production.

## Scenario v1

`tests/validation/scenarios/v1.py` (seed command `validation_seed`)
seeds, with deterministic IDs and fictional `@validation.local`
identities: tenant alpha (orgs VALHQ/VALLAB active, VALOLD archived;
root/division/department(sensitive boundary)/team units; sites) and
tenant beta; owner/checker/delegator/recipient/reader/creator users;
an LAB-only outsider; inactive-membership, suspended-assignment,
expired-assignment and revoked-assignment examples; system roles plus
`validation-reader` / `validation-creator` custom roles; tenant,
organization and unit scopes. Seeding uses existing bootstrap and
structure services inside tenant context.

After `up`/`reset`, run the real-API scenario as the restricted
`mova_app` role for the disposable database:

```powershell
$env:MOVA_VALIDATION_ENV = "1"
$env:DATABASE_URL = "<mova_app URL for mova_validation>"   # from local .env pattern, db name replaced
uv run python apps/api/manage.py validation_scenario
```

The runner (`tests/validation/scenarios/runner.py`) exercises real
endpoints and asserts persisted state and audit/outbox evidence:
direct access, inherited unit access, denied out-of-scope access,
sensitive-boundary denial, tenant isolation, governance maker-checker,
standard and sensitive delegation lifecycle (acceptance, Tier-2
approval, activation), suspend/reactivate/revoke, audit attribution,
expired/invalid authorization, and privilege-escalation probes. Run
it after a fresh `up`/`reset` (it creates governance/delegation rows).
A repeat run against a used database fails checks gracefully rather than
crashing: creating a site with an existing `(tenant, organization, code)`
returns HTTP 409 `site_code_conflict` (full rollback, no partial
audit/outbox) instead of an unhandled integrity error.

## PostgreSQL security layer

```powershell
$env:RUN_VALIDATION_RLS = "1"
$env:VALIDATION_ADMIN_DATABASE_URL = "<migrator URL for mova_validation>"
$env:VALIDATION_APP_DATABASE_URL = "<mova_app URL for mova_validation>"
uv run pytest tests/security/test_validation_rls.py -v
```

Verifies FORCE RLS tenant isolation, organization-context restriction,
cross-tenant insert rejection, and append-only audit under `mova_app`.
SQLite results are never presented as PostgreSQL/RLS evidence.

## Agent workflow

Standard process for future slices (also in `AGENTS.md`):
Plan → Build → Implementer tests → Independent FCC QA → Defect
resolution → Independent re-verification → Review → Commit → PR → CI →
Merge. The implementation agent autonomously assigns an independent
FCC tester with setup instructions, scenario definitions, expected
outcomes and a no-edit mandate; the tester brings up/resets this
environment, runs the scenario and security suites, and reports
separately. Implementer results are never independent QA evidence.

## Deferred

Browser/Playwright layer (proposed next increment); additional
per-module scenarios (finance, workforce, workflow) added as versioned
scenario files by the same pattern.
