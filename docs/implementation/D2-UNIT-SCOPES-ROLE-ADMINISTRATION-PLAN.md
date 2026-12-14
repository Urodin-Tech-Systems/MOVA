# Increment 1.2-D2 — Unit Scopes + Role Administration (BUILD record)

Approved by the product owner 2026-12-14. Governing: Architecture v2.1,
ADR-028, ADR-029, ADR-030, ADR-032 (future workflow integration), ADR-033,
ADR-034. Baseline: `main` at `ea3dd7e` (D1 merged via PR #17).

## Delivered slices

- **D2.1 Unit scope model** — `AccessScope.scope_type="unit"` with
  exactly-one-target database constraint, tenant/organisation consistency,
  unique unit scope per (tenant, unit), idempotent `ensure_scope(unit)`,
  server-side validation of unit tenant/org/status. Existing tenant/org/self
  behaviour unchanged; `self` remains inert.
- **D2.2 Inheritance evaluator** — Tier-3 classification in the permission
  registry (sensitive/platform → `none`; non-sensitive read → `read`; other
  non-sensitive → `manage`). `manage` inherits only for manage-class codes;
  it never grants distinct read codes. Sensitive permissions (incl.
  `audit.read`, `organization.structure.manage`, `organization.site.create`)
  remain `none`. Ancestor/subtree evaluation via D1 structure services;
  ReportingLine never influences authorization.
- **D2.3 Sensitive boundaries** — versioned `sensitive_boundary` boolean on
  `OrganizationalUnit`. Inherited sensitive reach blocked across a boundary;
  exact scope-unit access, explicit below-boundary grants, and tenant/org
  scopes unaffected. Boundary decisions snapshot the evaluated path in audit
  evidence (the boolean alone cannot reconstruct history).
- **D2.4 Role administration & governance** — organisation role
  rename/description/archive, diff-based permission bundles, assignment
  suspend/revoke. Minimal `GovernanceChange` maker-checker for sensitive
  additions, sensitive scope widening, and boundary create/remove: reason,
  before/after, impact preview, expected version, effective date required;
  maker cannot approve own proposal (backend-enforced); stale version → 409;
  pure removals/revocations apply immediately. System roles
  owner/admin/member remain bootstrap-managed and immutable here.
- **D2.5 Effective-access inspection** — read-only endpoint explaining
  allow/deny per permission: direct vs legacy-delegation source, exact vs
  inherited, inheritance class, boundary effects, reason codes. Strict
  tenant/org visibility; no mutation.
- **D2.6 Frontend** — `/authorization/roles` (roles, permission bundles with
  inheritance classification, unit-scoped assignment via the structure tree,
  suspend/revoke, effective-access inspection, governance proposal/checker
  queue) and sensitive-boundary proposal action on the structure page.

## Known limitation (deferred to D3)

Legacy delegation-derived grants remain in tenant permission evaluation
(ADR-030). D2 does not create/modify delegations, does not silently remove
the legacy path, and effective-access output tags such grants
`legacy_delegation`. D3 owns the delegation redesign.

## Verification (executed 2026-12-14, local workspace)

- `ruff check apps/api tests` — passed; `manage.py check` — 0 issues;
  `makemigrations --check --dry-run` — no changes.
- `pytest tests/unit tests/integration -q` — **121 passed** (SQLite defaults;
  unit/integration only, not RLS proof).
- `RUN_RLS_INTEGRATION=1 pytest tests/security -q` on local PostgreSQL after
  applying D2 migrations as migrator — **28 passed, 1 skipped** (the skipped
  Django-on-PostgreSQL concurrency test requires `TEST_DATABASE_URL`; genuine
  concurrent governance apply is covered by raw-psycopg tests in the same run).
- Frontend: `npm run lint`, `npm run typecheck`, `npm run test` (**41 passed**),
  `npm run build` (route `/authorization/roles`) — all passed.
- Browser verification (real Chrome via CDP against production frontend build
  + Django dev backend on local PostgreSQL): admin login, role administration,
  unit-scoped assignment creation, effective-access explanation, Tier-2
  proposal, independent checker approval, immediate revocation, read-only
  denial. Screenshots in `docs/implementation/screenshots/`
  (`roles-admin*.png`, `effective-access.png`, `governance-proposal.png`,
  `governance-approved.png`, `roles-denied.png`, `roles-revoked.png`).

Not deployed or released. No production users exist.
