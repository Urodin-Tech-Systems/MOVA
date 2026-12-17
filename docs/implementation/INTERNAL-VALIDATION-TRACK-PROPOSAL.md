# MOVA Internal Validation Track — Proposal (D3.6a §4, not yet implemented)

Status: **v0.1 implemented** (Internal Validation v0.1 slice) — disposable
environment lifecycle (`validation_env`), scenario v1 seeder and API
runner, PostgreSQL security layer, and the tester protocol in `AGENTS.md`.
See `docs/implementation/INTERNAL-VALIDATION.md`. This remains an internal
development/QA capability, not a MOVA customer-facing module and not an
AI-agent product feature. The browser/Playwright layer and per-module
scenarios remain future increments.

## Purpose

Give a coding agent a repeatable, isolated environment in which realistic
MOVA workflows can be exercised end to end — browser UI, API, and
database — by an *independent* tester agent, producing a separate test
report distinct from the implementer's own evidence.

## Proposed capabilities

1. **Demo environment lifecycle.** A management command (or script)
   `validation_env` with `up` / `reset` / `down` actions against a
   dedicated, disposable PostgreSQL database (never the development or
   production database), reusing the existing Docker/demo patterns where
   present. `reset` truncates/reseeds deterministically; all seed data
   uses reserved `.local` addresses and fictional names — never real
   personal data, and guarded by an environment-name check that refuses
   to run against production-like database names/hosts.
2. **Scenario seeding.** Versioned seed scenarios (Python fixtures +
   JSON scenario files under `tests/validation/scenarios/`) that create:
   demo tenants and organizations; organisational structures (units,
   placements, sites); users with tenant + organization memberships;
   roles, permission bundles and access scopes (tenant/org/unit);
   sensitive boundaries; effective-dated assignments.
3. **Workflow coverage.** Scripted scenarios asserting, through the real
   APIs and evaluator: direct access, inherited access (none/read/manage),
   denied access, sensitive-boundary blocking; governance proposals with
   maker-checker separation (maker cannot approve own; checker direct-only);
   delegation lifecycle (create → accept → sensitive Tier-2 approval →
   activate → suspend/reactivate/revoke, expiry); audit history and
   acting-as attribution; tenant/organization isolation probes.
4. **Three verification layers.** (a) API-level scenario runner (Python,
   httpx/requests) exercising the same endpoints the UI uses; (b)
   browser end-to-end tests (Playwright against the production frontend
   build + dev backend, reusing session/CSRF proxy patterns) with
   screenshot capture reviewed by the tester; (c) database-level checks
   (RLS under `mova_app`, audit append-only, outbox consistency) as in
   the existing `tests/security` suites.
5. **Independent tester protocol.** The implementing agent spawns a
   separate FCC QA agent with: the slice requirements, the scenario list,
   environment access instructions, and a strict no-edit mandate. The
   tester runs scenarios + suites, and reports commands, environments,
   pass/fail, defects with evidence, and untested areas. The final slice
   report quotes implementation evidence and independent tester evidence
   separately. If agent delegation is unavailable, the implementer must
   disclose that and perform a distinct review pass instead.
6. **Reproducibility.** Scenarios are code-reviewed, versioned with the
   repo, and extended per module (finance, workforce, workflow...) by
   adding scenario files + seeders, never by hand-editing a shared
   database. Each run starts from `reset`; scenario clocks are pinned
   where expiry/effective-dating matters; outputs (screenshots, exports)
   go to a scratch evidence directory that is never committed wholesale.

## Recommended implementation sequence

1. `validation_env` lifecycle command + safety guards + one minimal
   scenario (tenant/org/users/roles/scopes; direct + inherited + denied).
2. Governance maker-checker scenario + delegation lifecycle scenario.
3. Browser layer (Playwright smoke over the administration screens used
   by the scenario) with screenshot evidence.
4. Tester-agent protocol documented in `AGENTS.md` working protocol;
   required for slices touching authorization, governance, delegation,
   or money/stock/asset custody.

## Non-goals

No customer-facing demo mode, no production data copying, no new product
UI, no hosted multi-tenant QA service. The track exists to make agent-led
implementation independently verifiable, repeatedly and safely.
