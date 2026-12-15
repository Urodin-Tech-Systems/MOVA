# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D3.2 PostgreSQL evidence for acting-as audit fields.

Raw psycopg against the real (migrated) database: mova_app runtime role
sees delegated audit rows only inside their own tenant (FORCE RLS),
cannot UPDATE/DELETE them (append-only grants), and the database check
constraint rejects a half-set acting_for/delegation pair. Gated exactly
like test_rls_isolation.py (RUN_RLS_INTEGRATION=1); skipped, never faked,
otherwise.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import errors

load_dotenv()

pytestmark = pytest.mark.rls

RUN_RLS = os.environ.get("RUN_RLS_INTEGRATION") == "1"
APP_URL = os.environ.get("DATABASE_URL")
MIGRATOR_URL = os.environ.get("MIGRATION_DATABASE_URL")

if not RUN_RLS or not APP_URL or not MIGRATOR_URL:
    pytest.skip("Requires RUN_RLS_INTEGRATION=1 with DATABASE_URL/MIGRATION_DATABASE_URL", allow_module_level=True)


def connect(url):
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def set_context(conn, tenant_id=None):
    conn.execute("SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id) if tenant_id else "",))
    conn.execute("SELECT set_config('app.current_organization', '', false)")


def insert_tenant(conn, slug):
    tid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute(
        "INSERT INTO tenants (id, name, slug, status, created_at, updated_at) VALUES (%s,%s,%s,'active',now(),now())",
        (tid, slug, slug),
    )
    return tid


def insert_user(conn, email):
    uid = uuid.uuid4()
    conn.execute(
        "INSERT INTO users (id, password, last_login, is_superuser, email, full_name, is_active, is_staff, date_joined) VALUES (%s,'',NULL,false,%s,%s,true,false,now())",
        (uid, email, email),
    )
    return uid


def insert_membership(conn, tid, uid):
    mid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute(
        "INSERT INTO tenant_memberships (id, tenant_id, user_id, role, is_active, created_at) VALUES (%s,%s,%s,'owner',true,now())",
        (mid, tid, uid),
    )
    return mid


def seed_tenant(conn, prefix):
    tid = insert_tenant(conn, f"{prefix}-{uuid.uuid4().hex[:8]}")
    owner = insert_user(conn, f"{prefix}-owner-{uuid.uuid4().hex[:8]}@mova.local")
    recipient = insert_user(conn, f"{prefix}-rcpt-{uuid.uuid4().hex[:8]}@mova.local")
    owner_mid = insert_membership(conn, tid, owner)
    rcpt_mid = insert_membership(conn, tid, recipient)
    set_context(conn, tid)
    role_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'owner','Owner','','active',false,now(),now())",
        (role_id, tid),
    )
    scope_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO access_scopes (id, tenant_id, organization_id, scope_type, include_descendants, label, created_at) VALUES (%s,%s,NULL,'tenant',false,'',now())",
        (scope_id, tid),
    )
    assignment_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO role_assignments (id, tenant_id, membership_id, role_id, scope_id, status, effective_from, effective_to, assigned_by_id, reason, source, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'active',NULL,NULL,NULL,'','test',now(),now())",
        (assignment_id, tid, owner_mid, role_id, scope_id),
    )
    delegation_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO delegations (id, tenant_id, from_assignment_id, to_membership_id, status, effective_from, effective_to, reason, created_by_id, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',NULL,NULL,'',%s,now(),now())",
        (delegation_id, tid, assignment_id, rcpt_mid, owner),
    )
    audit_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,%s,%s,'organization.site.create','site','',NULL,NULL,'','test',now())",
        (audit_id, tid, recipient, owner, delegation_id),
    )
    return {
        "tenant": tid, "owner": owner, "recipient": recipient,
        "delegation": delegation_id, "audit": audit_id,
    }


@pytest.fixture()
def seeded():
    admin = connect(MIGRATOR_URL)
    a = seed_tenant(admin, "d32a")
    b = seed_tenant(admin, "d32b")
    yield a, b
    for d in (a, b):
        set_context(admin, d["tenant"])
        admin.execute("DELETE FROM audit_events WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM delegations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM role_assignments WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM roles WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM access_scopes WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenant_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenants WHERE id=%s", (d["tenant"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["owner"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["recipient"],))
    admin.close()


def test_delegated_audit_row_is_tenant_isolated_under_force_rls(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        row = app.execute(
            "SELECT actor_id, acting_for_id, delegation_id FROM audit_events WHERE id=%s", (a["audit"],)
        ).fetchone()
        assert row == (a["recipient"], a["owner"], a["delegation"])
        set_context(app, b["tenant"])
        assert app.execute("SELECT count(*) FROM audit_events WHERE id=%s", (a["audit"],)).fetchone()[0] == 0
        set_context(app, None)
        assert app.execute("SELECT count(*) FROM audit_events WHERE id=%s", (a["audit"],)).fetchone()[0] == 0


def test_delegated_audit_row_is_append_only_for_runtime_role(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute("UPDATE audit_events SET action='tampered' WHERE id=%s", (a["audit"],))
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute("DELETE FROM audit_events WHERE id=%s", (a["audit"],))


def test_half_set_acting_pair_rejected_by_database(seeded):
    a, _ = seeded
    admin = connect(MIGRATOR_URL)
    try:
        set_context(admin, a["tenant"])
        with pytest.raises(errors.CheckViolation):
            admin.execute(
                "INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,%s,NULL,'x.y','', '',NULL,NULL,'','test',now())",
                (uuid.uuid4(), a["tenant"], a["recipient"], a["owner"]),
            )
    finally:
        admin.close()
