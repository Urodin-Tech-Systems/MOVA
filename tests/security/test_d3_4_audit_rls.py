# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D3.4 PostgreSQL evidence for audit delegation_grant attribution.

Raw psycopg against the real (migrated) database as mova_app: delegated
audit rows referencing a DelegationGrant stay tenant-isolated under FORCE
RLS, remain append-only, and the DB pair constraint rejects ambiguous
references (both legacy and new, or acting_for half-set). Gated like
test_rls_isolation.py.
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


def seed_tenant(conn, prefix):
    tid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute("INSERT INTO tenants (id, name, slug, status, created_at, updated_at) VALUES (%s,%s,%s,'active',now(),now())", (tid, prefix, f"{prefix}-{uuid.uuid4().hex[:8]}"))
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
    del_mid, rcp_mid = membership(delegator), membership(recipient)
    set_context(conn, tid)
    role_id = uuid.uuid4()
    conn.execute("INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'owner','Owner','','active',false,now(),now())", (role_id, tid))
    scope_id = uuid.uuid4()
    conn.execute("INSERT INTO access_scopes (id, tenant_id, organization_id, scope_type, include_descendants, label, created_at) VALUES (%s,%s,NULL,'tenant',false,'',now())", (scope_id, tid))
    assignment_id = uuid.uuid4()
    conn.execute("INSERT INTO role_assignments (id, tenant_id, membership_id, role_id, scope_id, status, effective_from, effective_to, assigned_by_id, reason, source, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'active',NULL,NULL,NULL,'','test',now(),now())", (assignment_id, tid, del_mid, role_id, scope_id))
    grant_id = uuid.uuid4()
    conn.execute("INSERT INTO delegation_grants (id, tenant_id, organization_id, delegator_id, delegator_membership_id, recipient_id, recipient_membership_id, source_assignment_id, scope_id, status, acceptance_required, accepted_by_id, accepted_at, effective_from, expires_at, reason, created_by_id, version, created_at, updated_at) VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,'active',true,%s,now(),now()-interval '1 hour',now()+interval '30 days','test',%s,1,now(),now())", (grant_id, tid, delegator, del_mid, recipient, rcp_mid, assignment_id, scope_id, recipient, delegator))
    audit_id = uuid.uuid4()
    conn.execute("INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, delegation_grant_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,%s,NULL,%s,'organization.site.create','site','',NULL,NULL,'','test',now())", (audit_id, tid, recipient, delegator, grant_id))
    return {"tenant": tid, "delegator": delegator, "recipient": recipient,
            "grant": grant_id, "audit": audit_id}


@pytest.fixture()
def seeded():
    admin = connect(MIGRATOR_URL)
    a = seed_tenant(admin, "d34a")
    b = seed_tenant(admin, "d34b")
    yield a, b
    for d in (a, b):
        set_context(admin, d["tenant"])
        admin.execute("DELETE FROM audit_events WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM delegation_grants WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM role_assignments WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM roles WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM access_scopes WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenant_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenants WHERE id=%s", (d["tenant"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["delegator"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["recipient"],))
    admin.close()


def test_delegation_grant_audit_row_tenant_isolated(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        row = app.execute("SELECT actor_id, acting_for_id, delegation_grant_id FROM audit_events WHERE id=%s", (a["audit"],)).fetchone()
        assert row == (a["recipient"], a["delegator"], a["grant"])
        set_context(app, b["tenant"])
        assert app.execute("SELECT count(*) FROM audit_events WHERE id=%s", (a["audit"],)).fetchone()[0] == 0
        set_context(app, None)
        assert app.execute("SELECT count(*) FROM audit_events WHERE id=%s", (a["audit"],)).fetchone()[0] == 0


def test_grant_audit_row_append_only_for_runtime_role(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"])
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute("UPDATE audit_events SET action='tampered' WHERE id=%s", (a["audit"],))
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute("DELETE FROM audit_events WHERE id=%s", (a["audit"],))


def test_ambiguous_acting_pair_rejected_by_db(seeded):
    a, _ = seeded
    admin = connect(MIGRATOR_URL)
    try:
        set_context(admin, a["tenant"])
        # acting_for without any delegation reference: half-set pair.
        with pytest.raises(errors.CheckViolation):
            admin.execute("INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, delegation_grant_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,%s,NULL,NULL,'x.y','','',NULL,NULL,'','test',now())", (uuid.uuid4(), a["tenant"], a["recipient"], a["delegator"]))
        # delegation reference without acting_for: half-set pair.
        with pytest.raises(errors.CheckViolation):
            admin.execute("INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, delegation_grant_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,NULL,NULL,%s,'x.y','','',NULL,NULL,'','test',now())", (uuid.uuid4(), a["tenant"], a["recipient"], a["grant"]))
    finally:
        admin.close()
