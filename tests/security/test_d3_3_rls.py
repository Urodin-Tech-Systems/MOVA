# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D3.3 PostgreSQL evidence for delegation_grants FORCE RLS.

Raw psycopg against the real (migrated) database as the mova_app runtime
role: tenant isolation, organization-context requirement for org-bound
grants, WITH CHECK denial on cross-tenant insert, and the DB
no-self-delegation constraint. Gated like test_rls_isolation.py.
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


def set_context(conn, tenant_id=None, organization_id=None):
    conn.execute("SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id) if tenant_id else "",))
    conn.execute("SELECT set_config('app.current_organization', %s, false)", (str(organization_id) if organization_id else "",))


def seed_tenant(conn, prefix):
    tid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute("INSERT INTO tenants (id, name, slug, status, created_at, updated_at) VALUES (%s,%s,%s,'active',now(),now())", (tid, prefix, f"{prefix}-{uuid.uuid4().hex[:8]}"))
    org = uuid.uuid4()
    conn.execute("INSERT INTO organizations (id, tenant_id, name, code, status, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now(),now())", (org, tid, prefix, prefix.upper()[:3]))
    def user(email):
        uid = uuid.uuid4()
        conn.execute("INSERT INTO users (id, password, last_login, is_superuser, email, full_name, is_active, is_staff, date_joined) VALUES (%s,'',NULL,false,%s,%s,true,false,now())", (uid, email, email))
        return uid
    delegator = user(f"{prefix}-del-{uuid.uuid4().hex[:8]}@mova.local")
    recipient = user(f"{prefix}-rcp-{uuid.uuid4().hex[:8]}@mova.local")
    def membership(uid):
        mid = uuid.uuid4()
        set_context(conn, tid)
        conn.execute("INSERT INTO tenant_memberships (id, tenant_id, user_id, role, is_active, created_at) VALUES (%s,%s,%s,'owner',true,now())", (mid, tid, uid))
        return mid
    del_mid = membership(delegator)
    rcp_mid = membership(recipient)
    set_context(conn, tid)
    role_id = uuid.uuid4()
    conn.execute("INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'owner','Owner','','active',false,now(),now())", (role_id, tid))
    scope_id = uuid.uuid4()
    conn.execute("INSERT INTO access_scopes (id, tenant_id, organization_id, scope_type, include_descendants, label, created_at) VALUES (%s,%s,NULL,'tenant',false,'',now())", (scope_id, tid))
    assignment_id = uuid.uuid4()
    conn.execute("INSERT INTO role_assignments (id, tenant_id, membership_id, role_id, scope_id, status, effective_from, effective_to, assigned_by_id, reason, source, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'active',NULL,NULL,NULL,'','test',now(),now())", (assignment_id, tid, del_mid, role_id, scope_id))
    perm = conn.execute("SELECT id FROM permissions WHERE code='organization.site.read'").fetchone()
    assert perm, "permission catalogue must be seeded in the migrated database"
    def grant(organization_id, suffix):
        gid = uuid.uuid4()
        cols = "(id, tenant_id, organization_id, delegator_id, delegator_membership_id, recipient_id, recipient_membership_id, source_assignment_id, scope_id, status, acceptance_required, accepted_by_id, accepted_at, effective_from, expires_at, reason, created_by_id, version, created_at, updated_at)"
        # Org-bound rows need matching org context for RLS WITH CHECK.
        set_context(conn, tid, organization_id)
        conn.execute(
            f"INSERT INTO delegation_grants {cols} VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',true,NULL,NULL,now(),now()+interval '30 days','test',%s,1,now(),now())",
            (gid, tid, organization_id, delegator, del_mid, recipient, rcp_mid, assignment_id, scope_id, delegator),
        )
        dgp = uuid.uuid4()
        conn.execute("INSERT INTO delegation_grant_permissions (id, tenant_id, grant_id, permission_id, created_at) VALUES (%s,%s,%s,%s,now())", (dgp, tid, gid, perm[0]))
        return gid
    tenant_grant = grant(None, "tenant")
    org_grant = grant(org, "org")
    return {"tenant": tid, "org": org, "delegator": delegator, "recipient": recipient,
            "del_mid": del_mid, "rcp_mid": rcp_mid, "assignment": assignment_id,
            "scope": scope_id, "tenant_grant": tenant_grant, "org_grant": org_grant}


@pytest.fixture()
def seeded():
    admin = connect(MIGRATOR_URL)
    a = seed_tenant(admin, "d33a")
    b = seed_tenant(admin, "d33b")
    yield a, b
    for d in (a, b):
        set_context(admin, d["tenant"], d["org"])
        admin.execute("DELETE FROM delegation_grant_permissions WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM delegation_grants WHERE tenant_id=%s", (d["tenant"],))
        set_context(admin, d["tenant"])
        admin.execute("DELETE FROM role_assignments WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM roles WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM access_scopes WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenant_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM organizations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenants WHERE id=%s", (d["tenant"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["delegator"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["recipient"],))
    admin.close()


def test_grants_tenant_isolated_under_force_rls(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        assert app.execute("SELECT count(*) FROM delegation_grants WHERE tenant_id=%s", (a["tenant"],)).fetchone()[0] == 1
        # Through-rows follow the tenant-only role_permissions policy
        # precedent: both permission rows are visible in tenant context.
        assert app.execute("SELECT count(*) FROM delegation_grant_permissions WHERE tenant_id=%s", (a["tenant"],)).fetchone()[0] == 2
        assert app.execute("SELECT count(*) FROM delegation_grants WHERE id=%s", (b["tenant_grant"],)).fetchone()[0] == 0
        set_context(app, None)
        assert app.execute("SELECT count(*) FROM delegation_grants").fetchone()[0] == 0


def test_org_bound_grant_requires_organization_context(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], None)
        assert app.execute("SELECT count(*) FROM delegation_grants WHERE id=%s", (a["org_grant"],)).fetchone()[0] == 0
        set_context(app, a["tenant"], a["org"])
        assert app.execute("SELECT count(*) FROM delegation_grants WHERE id=%s", (a["org_grant"],)).fetchone()[0] == 1


def test_cross_tenant_insert_denied_by_with_check(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO delegation_grants (id, tenant_id, organization_id, delegator_id, delegator_membership_id, recipient_id, recipient_membership_id, source_assignment_id, scope_id, status, acceptance_required, accepted_by_id, accepted_at, effective_from, expires_at, reason, created_by_id, version, created_at, updated_at) VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,'pending',true,NULL,NULL,now(),now()+interval '1 day','x',%s,1,now(),now())",
                (uuid.uuid4(), b["tenant"], a["delegator"], a["del_mid"], a["recipient"], a["rcp_mid"], a["assignment"], a["scope"], a["delegator"]),
            )


def test_self_delegation_rejected_by_db_constraint(seeded):
    a, _ = seeded
    admin = connect(MIGRATOR_URL)
    try:
        set_context(admin, a["tenant"])
        with pytest.raises(errors.CheckViolation):
            admin.execute(
                "INSERT INTO delegation_grants (id, tenant_id, organization_id, delegator_id, delegator_membership_id, recipient_id, recipient_membership_id, source_assignment_id, scope_id, status, acceptance_required, accepted_by_id, accepted_at, effective_from, expires_at, reason, created_by_id, version, created_at, updated_at) VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,'pending',true,NULL,NULL,now(),now()+interval '1 day','x',%s,1,now(),now())",
                (uuid.uuid4(), a["tenant"], a["delegator"], a["del_mid"], a["delegator"], a["del_mid"], a["assignment"], a["scope"], a["delegator"]),
            )
    finally:
        admin.close()
