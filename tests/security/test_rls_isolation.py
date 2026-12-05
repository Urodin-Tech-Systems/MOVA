"""PostgreSQL row-level security and tenant-isolation tests.

These tests require a real PostgreSQL database provisioned with the
mova_migrator (schema owner) and mova_app (NOBYPASSRLS runtime) roles.

Run with:
    $env:RUN_RLS_INTEGRATION = "1"
    uv run pytest tests/security -v

They are skipped by default because SQLite cannot prove PostgreSQL RLS
behaviour. CI sets RUN_RLS_INTEGRATION=1 and fails if these are skipped.
"""
from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

load_dotenv()

pytestmark = pytest.mark.rls

RUN_RLS = os.environ.get("RUN_RLS_INTEGRATION") == "1"
APP_URL = os.environ.get("DATABASE_URL")
MIGRATOR_URL = os.environ.get("MIGRATION_DATABASE_URL")

if not RUN_RLS:
    pytest.skip(
        "Set RUN_RLS_INTEGRATION=1 to run PostgreSQL RLS tests",
        allow_module_level=True,
    )
if not APP_URL or not MIGRATOR_URL:
    pytest.skip(
        "DATABASE_URL and MIGRATION_DATABASE_URL are required for RLS tests",
        allow_module_level=True,
    )


def connect(url: str) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def set_context(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> None:
    if tenant_id is not None:
        conn.execute(
            "SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id),)
        )
        conn.execute(
            "SELECT set_config('app.current_organization', %s, false)",
            (str(organization_id) if organization_id is not None else "",),
        )
    elif organization_id is not None:
        conn.execute(
            "SELECT set_config('app.current_organization', %s, false)",
            (str(organization_id),),
        )
    if user_id is not None:
        conn.execute(
            "SELECT set_config('app.current_user', %s, false)", (str(user_id),)
        )


def insert_tenant(conn: psycopg.Connection, name: str, slug: str) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO tenants (id, name, slug, status, created_at, updated_at)
        VALUES (%s, %s, %s, 'active', now(), now())
        """,
        (tenant_id, name, slug),
    )
    return tenant_id


def insert_organization(
    conn: psycopg.Connection, tenant_id: uuid.UUID, name: str, code: str
) -> uuid.UUID:
    organization_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO organizations
            (id, tenant_id, name, code, status, created_at, updated_at)
        VALUES (%s, %s, %s, %s, 'active', now(), now())
        """,
        (organization_id, tenant_id, name, code),
    )
    return organization_id


def insert_site(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    organization_id: uuid.UUID,
    name: str,
    code: str,
) -> uuid.UUID:
    site_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO sites
            (id, tenant_id, organization_id, name, code, status, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, 'active', now(), now())
        """,
        (site_id, tenant_id, organization_id, name, code),
    )
    return site_id


def insert_user(conn: psycopg.Connection, email: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    conn.execute(
        """
        INSERT INTO users
            (id, password, last_login, is_superuser, email, full_name,
             is_active, is_staff, date_joined)
        VALUES (%s, '', NULL, false, %s, %s, true, false, now())
        """,
        (user_id, email, email),
    )
    return user_id


def insert_memberships(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_membership_id = uuid.uuid4()
    organization_membership_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO tenant_memberships
            (id, tenant_id, user_id, role, is_active, created_at)
        VALUES (%s, %s, %s, 'owner', true, now())
        """,
        (tenant_membership_id, tenant_id, user_id),
    )
    conn.execute(
        """
        INSERT INTO organization_memberships
            (id, tenant_id, organization_id, user_id, role, is_active, created_at)
        VALUES (%s, %s, %s, %s, 'owner', true, now())
        """,
        (organization_membership_id, tenant_id, organization_id, user_id),
    )
    return tenant_membership_id, organization_membership_id


def insert_role(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    code: str,
    organization_id: uuid.UUID | None = None,
) -> uuid.UUID:
    role_id = uuid.uuid4()
    set_context(conn, tenant_id, organization_id)
    conn.execute(
        """
        INSERT INTO roles
            (id, tenant_id, organization_id, code, name, description,
             status, is_system, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, '', 'active', false, now(), now())
        """,
        (role_id, tenant_id, organization_id, code, code.title()),
    )
    return role_id


def insert_role_permission(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    role_id: uuid.UUID,
    permission_code: str,
) -> None:
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO role_permissions (id, tenant_id, role_id, permission_id, created_at)
        SELECT %s, %s, %s, id, now() FROM permissions WHERE code = %s
        """,
        (uuid.uuid4(), tenant_id, role_id, permission_code),
    )


def insert_scope(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    scope_type: str,
    organization_id: uuid.UUID | None = None,
) -> uuid.UUID:
    scope_id = uuid.uuid4()
    set_context(conn, tenant_id, organization_id)
    conn.execute(
        """
        INSERT INTO access_scopes
            (id, tenant_id, organization_id, scope_type, include_descendants,
             label, created_at)
        VALUES (%s, %s, %s, %s, false, '', now())
        """,
        (scope_id, tenant_id, organization_id, scope_type),
    )
    return scope_id


def insert_role_assignment(
    conn: psycopg.Connection,
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_id: uuid.UUID,
    scope_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
) -> uuid.UUID:
    assignment_id = uuid.uuid4()
    set_context(conn, tenant_id, organization_id)
    conn.execute(
        """
        INSERT INTO role_assignments
            (id, tenant_id, membership_id, role_id, scope_id, status,
             effective_from, effective_to, assigned_by_id, reason, source,
             created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, 'active', NULL, NULL, NULL, '', 'test',
                now(), now())
        """,
        (assignment_id, tenant_id, membership_id, role_id, scope_id),
    )
    return assignment_id


def insert_audit_event(
    conn: psycopg.Connection, tenant_id: uuid.UUID, actor_id: uuid.UUID, action: str
) -> uuid.UUID:
    audit_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO audit_events
            (id, tenant_id, actor_id, action, target_type, target_id,
             before, after, correlation_id, source, created_at)
        VALUES (%s, %s, %s, %s, '', '', NULL, NULL, '', 'test', now())
        """,
        (audit_id, tenant_id, actor_id, action),
    )
    return audit_id


def insert_outbox_event(conn: psycopg.Connection, tenant_id: uuid.UUID) -> uuid.UUID:
    event_id = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO outbox_events
            (id, tenant_id, event_type, aggregate_type, aggregate_id,
             payload, occurred_at, published_at, correlation_id)
        VALUES (%s, %s, 'test.created', 'site', %s, %s, now(), NULL, '')
        """,
        (event_id, tenant_id, str(uuid.uuid4()), Jsonb({})),
    )
    return event_id


def cleanup(
    conn: psycopg.Connection,
    tenant_ids: list[uuid.UUID],
    user_ids: list[uuid.UUID],
    organization_ids: list[uuid.UUID] | None = None,
) -> None:
    for tenant_id in tenant_ids:
        for organization_id in [None, *(organization_ids or [])]:
            set_context(conn, tenant_id, organization_id)
            conn.execute(
                "DELETE FROM role_assignments WHERE tenant_id = %s", (tenant_id,)
            )
            conn.execute("DELETE FROM delegations WHERE tenant_id = %s", (tenant_id,))
            conn.execute(
                "DELETE FROM role_permissions WHERE tenant_id = %s", (tenant_id,)
            )
            conn.execute("DELETE FROM roles WHERE tenant_id = %s", (tenant_id,))
            conn.execute(
                "DELETE FROM access_scopes WHERE tenant_id = %s", (tenant_id,)
            )
        set_context(conn, tenant_id)
        conn.execute("DELETE FROM audit_events WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM outbox_events WHERE tenant_id = %s", (tenant_id,))
        conn.execute(
            "DELETE FROM organization_memberships WHERE tenant_id = %s", (tenant_id,)
        )
        conn.execute("DELETE FROM tenant_memberships WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM sites WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM organizations WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
    conn.execute("DELETE FROM platform_admin_assignments WHERE user_id = ANY(%s)", (user_ids,))
    conn.execute("DELETE FROM users WHERE id = ANY(%s)", (user_ids,))


@pytest.fixture()
def tenant_data():
    admin = connect(MIGRATOR_URL)
    tenant_a = insert_tenant(admin, "Tenant A", f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_b = insert_tenant(admin, "Tenant B", f"tenant-b-{uuid.uuid4().hex[:8]}")
    org_a = insert_organization(admin, tenant_a, "Org A", "A")
    org_a2 = insert_organization(admin, tenant_a, "Org A2", "A2")
    org_b = insert_organization(admin, tenant_b, "Org B", "B")
    site_a = insert_site(admin, tenant_a, org_a, "Site A", "A-01")
    site_b = insert_site(admin, tenant_b, org_b, "Site B", "B-01")
    user_a = insert_user(admin, f"user-a-{uuid.uuid4().hex[:8]}@mova.local")
    user_b = insert_user(admin, f"user-b-{uuid.uuid4().hex[:8]}@mova.local")
    membership_a, org_membership_a = insert_memberships(admin, tenant_a, org_a, user_a)
    membership_b, _ = insert_memberships(admin, tenant_b, org_b, user_b)
    set_context(admin, tenant_a)
    admin.execute(
        """
        INSERT INTO organization_memberships
            (id, tenant_id, organization_id, user_id, role, is_active, created_at)
        VALUES (%s, %s, %s, %s, 'owner', true, now())
        """,
        (uuid.uuid4(), tenant_a, org_a2, user_a),
    )
    role_a = insert_role(admin, tenant_a, "owner")
    role_b = insert_role(admin, tenant_b, "owner")
    org_role_a = insert_role(admin, tenant_a, "org-owner", org_a2)
    insert_role_permission(admin, tenant_a, role_a, "organization.site.read")
    insert_role_permission(admin, tenant_b, role_b, "organization.site.read")
    insert_role_permission(admin, tenant_a, org_role_a, "organization.site.read")
    scope_a = insert_scope(admin, tenant_a, "tenant")
    scope_b = insert_scope(admin, tenant_b, "tenant")
    org_scope_a2 = insert_scope(admin, tenant_a, "organization", org_a2)
    assignment_a = insert_role_assignment(
        admin, tenant_a, membership_a, role_a, scope_a
    )
    assignment_b = insert_role_assignment(
        admin, tenant_b, membership_b, role_b, scope_b
    )
    org_assignment_a2 = insert_role_assignment(
        admin, tenant_a, membership_a, org_role_a, org_scope_a2, org_a2
    )
    audit_a = insert_audit_event(admin, tenant_a, user_a, "test.a")
    insert_audit_event(admin, tenant_b, user_b, "test.b")
    outbox_a = insert_outbox_event(admin, tenant_a)
    insert_outbox_event(admin, tenant_b)

    yield {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "org_a": org_a,
        "org_a2": org_a2,
        "org_b": org_b,
        "site_a": site_a,
        "site_b": site_b,
        "user_a": user_a,
        "user_b": user_b,
        "membership_a": membership_a,
        "org_membership_a": org_membership_a,
        "role_a": role_a,
        "role_b": role_b,
        "org_role_a": org_role_a,
        "scope_a": scope_a,
        "scope_b": scope_b,
        "org_scope_a2": org_scope_a2,
        "assignment_a": assignment_a,
        "assignment_b": assignment_b,
        "org_assignment_a2": org_assignment_a2,
        "audit_a": audit_a,
        "outbox_a": outbox_a,
    }

    cleanup(
        admin,
        [tenant_a, tenant_b],
        [user_a, user_b],
        [org_a, org_a2, org_b],
    )
    admin.close()


def test_fails_closed_without_tenant_context(tenant_data):
    with connect(APP_URL) as app:
        assert app.execute("SELECT count(*) FROM sites").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM organizations").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM tenants").fetchone()[0] == 0


def test_tenant_sees_only_own_sites(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        rows = app.execute("SELECT id, tenant_id FROM sites").fetchall()
        assert rows == [(tenant_data["site_a"], tenant_data["tenant_a"])]

        set_context(app, tenant_data["tenant_b"])
        rows = app.execute("SELECT id, tenant_id FROM sites").fetchall()
        assert rows == [(tenant_data["site_b"], tenant_data["tenant_b"])]


def test_cannot_insert_row_for_another_tenant(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(
                """
                INSERT INTO sites
                    (id, tenant_id, organization_id, name, code, status,
                     created_at, updated_at)
                VALUES (%s, %s, %s, 'Cross tenant', 'X-01', 'active', now(), now())
                """,
                (uuid.uuid4(), tenant_data["tenant_b"], uuid.uuid4()),
            )


def test_cannot_update_another_tenant_row(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        result = app.execute(
            "UPDATE sites SET name = 'tampered' WHERE id = %s",
            (tenant_data["site_b"],),
        )
        assert result.rowcount == 0


def test_membership_self_read_without_tenant_context(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, user_id=tenant_data["user_a"])
        rows = app.execute("SELECT user_id FROM tenant_memberships").fetchall()
        assert rows == [(tenant_data["user_a"],)]


def test_audit_events_are_append_only_for_runtime_role(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        assert (
            app.execute(
                "SELECT count(*) FROM audit_events WHERE id = %s",
                (tenant_data["audit_a"],),
            ).fetchone()[0]
            == 1
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(
                "UPDATE audit_events SET action = 'tampered' WHERE id = %s",
                (tenant_data["audit_a"],),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(
                "DELETE FROM audit_events WHERE id = %s", (tenant_data["audit_a"],)
            )


def test_outbox_isolated_by_tenant(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        rows = app.execute("SELECT id FROM outbox_events").fetchall()
        assert rows == [(tenant_data["outbox_a"],)]


def test_authorization_entities_fail_closed_without_tenant_context(tenant_data):
    with connect(APP_URL) as app:
        for table in ["roles", "access_scopes", "role_assignments", "delegations"]:
            assert app.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_authorization_entities_are_tenant_isolated(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        assert app.execute("SELECT id FROM roles").fetchall() == [
            (tenant_data["role_a"],)
        ]
        assert app.execute("SELECT id FROM role_assignments").fetchall() == [
            (tenant_data["assignment_a"],)
        ]

        set_context(app, tenant_data["tenant_b"])
        assert app.execute("SELECT id FROM roles").fetchall() == [
            (tenant_data["role_b"],)
        ]
        assert app.execute("SELECT id FROM role_assignments").fetchall() == [
            (tenant_data["assignment_b"],)
        ]


def test_cannot_insert_authorization_row_for_another_tenant(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(
                """
                INSERT INTO roles
                    (id, tenant_id, organization_id, code, name, description,
                     status, is_system, created_at, updated_at)
                VALUES (%s, %s, NULL, 'cross', 'Cross', '', 'active', false,
                        now(), now())
                """,
                (uuid.uuid4(), tenant_data["tenant_b"]),
            )


def test_organization_scope_requires_matching_organization_context(tenant_data):
    with connect(APP_URL) as app:
        set_context(app, tenant_data["tenant_a"])
        tenant_roles = {row[0] for row in app.execute("SELECT id FROM roles").fetchall()}
        assert tenant_roles == {tenant_data["role_a"]}
        assert app.execute("SELECT id FROM access_scopes").fetchall() == [
            (tenant_data["scope_a"],)
        ]

        set_context(app, tenant_data["tenant_a"], tenant_data["org_a2"])
        organization_roles = {
            row[0] for row in app.execute("SELECT id FROM roles").fetchall()
        }
        assert organization_roles == {
            tenant_data["role_a"],
            tenant_data["org_role_a"],
        }
        assert {row[0] for row in app.execute("SELECT id FROM role_assignments").fetchall()} == {
            tenant_data["assignment_a"],
            tenant_data["org_assignment_a2"],
        }

        set_context(app, tenant_data["tenant_a"], tenant_data["org_a"])
        assert {row[0] for row in app.execute("SELECT id FROM roles").fetchall()} == {
            tenant_data["role_a"]
        }


def test_permission_catalogue_is_read_only_for_runtime_role(tenant_data):
    with connect(APP_URL) as app:
        assert app.execute(
            "SELECT count(*) FROM permissions WHERE code = 'organization.site.read'"
        ).fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute("UPDATE permissions SET name = 'Tampered'")


def test_platform_admin_assignments_are_read_only_for_runtime_role(tenant_data):
    admin = connect(MIGRATOR_URL)
    admin.execute(
        """
        INSERT INTO platform_admin_assignments
            (id, user_id, role, status, effective_from, effective_to,
             granted_by_id, reason, created_at)
        VALUES (%s, %s, 'platform_admin', 'active', NULL, NULL, NULL, '', now())
        """,
        (uuid.uuid4(), tenant_data["user_a"]),
    )
    admin.close()

    with connect(APP_URL) as app:
        assert app.execute(
            "SELECT count(*) FROM platform_admin_assignments WHERE user_id = %s",
            (tenant_data["user_a"],),
        ).fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute("UPDATE platform_admin_assignments SET status = 'revoked'")
