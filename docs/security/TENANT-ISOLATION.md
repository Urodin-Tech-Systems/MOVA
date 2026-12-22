# Tenant isolation and application security boundary

MOVA treats the tenant as the commercial and security boundary. Organisations, sites and operational records live inside a tenant. Tenant-owned records carry an immutable `tenant_id`; organization-scoped records also carry `organization_id`.

Security is enforced in layers. No single control is treated as sufficient on its own.

## Identity and context

1. Django authenticates the request user.
2. Tenant context is resolved from the user's active tenant membership.
3. Organization context is verified against active organization membership.
4. Client-supplied identifiers can select a context, but do not prove membership or grant access.
5. Application services and querysets operate within the verified context.

A missing or invalid context must deny access. The application must not silently fall back to a wider tenant or platform context.

## Authorization

MOVA uses an action-level permission registry and deny-by-default authorization. Role assignment, permission inheritance, organization scope and sensitive boundaries are evaluated server-side. Hiding a control in the frontend is presentation, not access control.

For D4.1, the registry adds only:

| Permission | Classification | Scope |
|---|---|---|
| `workflow.definition.read` | Non-sensitive; read inheritance | Organization required |
| `workflow.definition.manage` | Sensitive; no inheritance | Organization required |

The seed migration adds these permissions to the existing system owner and administrator roles. The authorization evaluator semantics were not changed as part of D4.1.

## Database enforcement

PostgreSQL RLS is defence in depth alongside application authorization and relational constraints.

The D4.1 workflow migrations apply the following controls on `workflow_definitions` and `workflow_versions`:

- Enable and force row-level security.
- Require both `mova_current_tenant()` and `mova_current_organization()`.
- Apply matching tenant and organization conditions in `USING` and `WITH CHECK`.
- Grant the runtime role `mova_app` table access only when that role exists.
- Leave context missing or mismatched as a fail-closed condition.

The runtime role is not intended to bypass RLS. Migrations run through the existing schema-owner/migrator process.

## D4.1/D4.2 lifecycle and schema protections

The D4.1 schema and PostgreSQL trigger migration protect the workflow-definition records:

- Definition tenant and organization ownership cannot be changed.
- Version tenant, organization and definition ownership cannot be changed.
- A published version's configuration, sequence and publication evidence cannot be edited.
- Activation evidence can only be added on the published-to-active transition.
- Retirement evidence can only be added on retirement.
- Retired versions are terminal and cannot be reactivated.
- Published, active and retired versions cannot be deleted.
- Database uniqueness constraints prevent duplicate definition codes within an organization, duplicate version sequences and more than one active version per definition.

D4.2 adds explicit, derived `schema_version` storage on `workflow_versions`:

- `schema_version` must be positive when present.
- `validated`, `published` and `active` versions must have a non-null `schema_version`.
- The PostgreSQL trigger `trg_wfversion_schema_version_immutable` rejects changes to `schema_version` once a version is published, active or retired.
- Model `save()`/`clean()` synchronizes `schema_version` from the authoritative configuration and validates the configuration before a version can become `validated`, `published` or `active`; direct mutation of the derived column is rejected.

Full JSON schema and semantic validation runs in the deterministic application validator, not in PostgreSQL. Raw SQL that bypasses model/service paths remains subject to the database constraints, RLS policies and triggers, but not to full semantic validation.

## D4.3 simulation scoping and read-only controls

D4.3 simulation and resolver services operate strictly within the caller-supplied tenant and organisation scope:

- The organisation must exist in the supplied tenant; the definition and version must exist in that organisation; the requester must be an active user with active tenant and organisation memberships.
- Resolver queries filter by tenant and organisation for units, placements, unit assignments, reporting lines, roles and role assignments. Foreign-tenant organisations, cross-organisation definitions/versions, foreign units, other-organisation reporting lines and role assignments scoped only to another organisation are not resolved.
- `role_holder` accepts only active roles with active assignments, active tenant membership and active user, effective dates covering `as_of`, and a tenant scope in the tenant or an organisation scope matching the simulation organisation. Unit-only and other-organisation scopes are ignored.
- Simulation performs read-only `SELECT` queries only. Tests capture executed SQL and verify no `INSERT`, `UPDATE`, `DELETE`, `CREATE` or `DROP`, and confirm workflow, assignment, role, governance, audit, outbox, user and membership record counts are unchanged.
- Invalid configuration returns before any database query. The simulation result is not persisted and creates no audit, outbox, task, inbox, notification, timer or business records.
- D4.3 adds no migration or schema change; existing D4.1/D4.2 FORCE RLS and trigger controls remain unchanged.

## Verification

SQLite verifies model and functional behaviour, but it does not enforce PostgreSQL RLS or execute the PostgreSQL-only trigger migrations. PostgreSQL behaviour is covered by gated security modules that connect as the restricted `mova_app` runtime role.

On 20 December 2026, the disposable validation database `mova_validation_d41` was migrated with the D4.1/D4.2 workflow migrations (including `workflow.0004_workflow_schema_version` and `workflow.0005_insert_and_ownership_guards`) and exercised with `RUN_RLS_INTEGRATION=1`. `tests/security/test_d4_1_workflow_rls.py` and `tests/security/test_d4_2_workflow_schema_constraints.py` passed 11 raw-role tests (7 D4.1 + 4 D4.2), covering missing-context denial, cross-tenant and cross-organization isolation, `WITH CHECK`, ownership/lifecycle triggers, creation-time ownership/draft-only insert triggers, uniqueness, concurrent activation, schema-version constraints and post-publication schema-version immutability. D4.3 adds no schema or migration; its 25 focused simulation tests ran on SQLite and verify tenant/organisation filtering, read-only behaviour and side-effect absence at the application layer, not PostgreSQL RLS as `mova_app`.

The default `tests/security` invocation without PostgreSQL settings skipped 29 gated modules; skipped tests are not evidence of isolation.

Independent FCC QA has not been performed. See [Testing Strategy](../testing/STRATEGY.md) and the dated D4.1/D4.2/D4.3 entries in the [Implementation Log](../../IMPLEMENTATION_LOG.md).

## Operational handling

- Keep `.env`, credentials, database URLs, API keys and private keys out of Git.
- Use synthetic data for local development and validation.
- Do not run destructive tests against persistent development data.
- Do not use a database owner or superuser run as evidence of runtime-role RLS behaviour.
- Record the environment and database role used for every security test.


### Workflow creation-time enforcement

Migration workflow.0005_insert_and_ownership_guards adds PostgreSQL insert triggers that verify a workflow definition's organization belongs to its tenant and that a workflow version's tenant and organization match its parent definition. Version rows must be created as drafts without publication, activation or retirement evidence. The corresponding Django save paths enforce these rules as well. PostgreSQL regression tests exercise the triggers directly with tenant/organization context, separately from the RLS visibility tests.
