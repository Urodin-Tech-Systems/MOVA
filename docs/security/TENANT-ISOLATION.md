# Tenant Isolation

MOVA treats the tenant as the commercial and security boundary. Organizations,
sites and operational records live inside a tenant. Tenant-owned tables carry an
immutable `tenant_id`; organization-scoped records also carry `organization_id`.

## Controls

Tenant isolation is enforced by layers, not by a single mechanism:

1. **Verified identity and membership** — the request user comes from Django
   authentication. Tenant context is selected from an active
   `TenantMembership`; a client-supplied `X-Tenant-ID` is only a selector and is
   ignored unless it matches the authenticated user's membership.
2. **Application authorization** — DRF permissions deny by default. The
   `HasTenantContext` permission rejects requests that did not resolve a tenant.
   Query sets filter by `tenant_id`; cross-tenant organization IDs are rejected.
3. **Database constraints** — foreign keys and unique constraints include the
   tenant where required (for example, organization code is unique per tenant).
4. **PostgreSQL row-level security** — defence in depth. Every tenant-owned
   table has RLS enabled and forced. Policies use `mova_current_tenant()` and
   `mova_current_user()`, which read transaction-local `app.current_tenant` and
   `app.current_user` settings. With no context, policies fail closed.

## Database roles

- `mova_migrator` — schema owner. Runs migrations. Subject to forced RLS.
- `mova_app` — runtime role. `NOBYPASSRLS`. Has CRUD grants on tenant tables and
  `SELECT`/`INSERT` only on `audit_events`.
- Local bootstrap (`SEED_DATABASE_URL`) — superuser used only by the local seed
  command.

The runtime role never receives `BYPASSRLS`. `audit_events` is append-only for the
runtime role; corrections must use reversals or new records.

## Context lifecycle

`tenant_context()` opens a transaction and calls
`set_config('app.current_tenant', ..., true)`. The `true` argument makes the
setting transaction-local, so it cannot leak through a reused connection.
`user_context()` does the same for `app.current_user` while resolving
memberships. Context is reset when the context manager exits.

## Verification

`tests/security/test_rls_isolation.py` runs against real PostgreSQL and verifies:

- queries return zero rows when no tenant context is set;
- tenant A cannot read or update tenant B rows;
- cross-tenant inserts are rejected by the policy;
- a user can read their own membership rows without a tenant selector;
- `audit_events` cannot be updated or deleted by the runtime role;
- outbox events are tenant-isolated.

The suite is skip-by-default for SQLite-only runs and is release-blocking in CI
with `RUN_RLS_INTEGRATION=1`. A skipped RLS suite is not evidence of isolation.
