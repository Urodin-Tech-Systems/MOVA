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
    user_id: uuid.UUID | None = None,
) -> None:
    if tenant_id is not None:
        conn.execute(
            "SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id),)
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
) -> None:
    set_context(conn, tenant_id)
    conn.execute(
        """
        INSERT INTO tenant_memberships
            (id, tenant_id, user_id, role, is_active, created_at)
        VALUES (%s, %s, %s, 'owner', true, now())
        """,
        (uuid.uuid4(), tenant_id, user_id),
    )
    conn.execute(
        """
        INSERT INTO organization_memberships
            (id, tenant_id, organization_id, user_id, role, is_active, created_at)
        VALUES (%s, %s, %s, %s, 'owner', true, now())
        """,
        (uuid.uuid4(), tenant_id, organization_id, user_id),
    )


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
    conn: psycopg.Connection, tenant_ids: list[uuid.UUID], user_ids: list[uuid.UUID]
) -> None:
    for tenant_id in tenant_ids:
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
    conn.execute("DELETE FROM users WHERE id = ANY(%s)", (user_ids,))


@pytest.fixture()
def tenant_data():
    admin = connect(MIGRATOR_URL)
    tenant_a = insert_tenant(admin, "Tenant A", f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_b = insert_tenant(admin, "Tenant B", f"tenant-b-{uuid.uuid4().hex[:8]}")
    org_a = insert_organization(admin, tenant_a, "Org A", "A")
    org_b = insert_organization(admin, tenant_b, "Org B", "B")
    site_a = insert_site(admin, tenant_a, org_a, "Site A", "A-01")
    site_b = insert_site(admin, tenant_b, org_b, "Site B", "B-01")
    user_a = insert_user(admin, f"user-a-{uuid.uuid4().hex[:8]}@mova.local")
    user_b = insert_user(admin, f"user-b-{uuid.uuid4().hex[:8]}@mova.local")
    insert_memberships(admin, tenant_a, org_a, user_a)
    insert_memberships(admin, tenant_b, org_b, user_b)
    audit_a = insert_audit_event(admin, tenant_a, user_a, "test.a")
    insert_audit_event(admin, tenant_b, user_b, "test.b")
    outbox_a = insert_outbox_event(admin, tenant_a)
    insert_outbox_event(admin, tenant_b)

    yield {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "site_a": site_a,
        "site_b": site_b,
        "user_a": user_a,
        "user_b": user_b,
        "audit_a": audit_a,
        "outbox_a": outbox_a,
    }

    cleanup(admin, [tenant_a, tenant_b], [user_a, user_b])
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
