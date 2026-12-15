# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D3.6a PostgreSQL evidence: legacy inventory under FORCE RLS / mova_app.

Seeds two tenants with one legacy delegation each via the migrator
connection (raw SQL, like test_d3_3_rls.py), then runs the actual
``inventory_legacy_delegations`` management command in a subprocess with
DATABASE_URL pointing at the restricted ``mova_app`` runtime role:

- with explicit ``--tenant-id`` values the command inventories each
  tenant inside its own context and sees exactly that tenant's records;
- without tenant ids it cannot enumerate tenants under FORCE RLS and
  must exit non-zero with an INCOMPLETE report (never a false zero);
- a bogus tenant id is reported as a failure, not zero records.

Gated like the other raw-RLS suites (RUN_RLS_INTEGRATION=1 plus
DATABASE_URL / MIGRATION_DATABASE_URL from the environment).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()

pytestmark = pytest.mark.rls

RUN_RLS = os.environ.get("RUN_RLS_INTEGRATION") == "1"
APP_URL = os.environ.get("DATABASE_URL")
MIGRATOR_URL = os.environ.get("MIGRATION_DATABASE_URL")

if not RUN_RLS or not APP_URL or not MIGRATOR_URL:
    pytest.skip("Requires RUN_RLS_INTEGRATION=1 with DATABASE_URL/MIGRATION_DATABASE_URL", allow_module_level=True)

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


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

    def user(tag):
        uid = uuid.uuid4()
        conn.execute("INSERT INTO users (id, password, last_login, is_superuser, email, full_name, is_active, is_staff, date_joined) VALUES (%s,'',NULL,false,%s,%s,true,false,now())", (uid, f"{prefix}-{tag}-{uuid.uuid4().hex[:8]}@mova.local", tag))
        mid = uuid.uuid4()
        conn.execute("INSERT INTO tenant_memberships (id, tenant_id, user_id, role, is_active, created_at) VALUES (%s,%s,%s,'member',true,now())", (mid, tid, uid))
        conn.execute("INSERT INTO organization_memberships (id, tenant_id, organization_id, user_id, role, is_active, created_at) VALUES (%s,%s,%s,%s,'member',true,now())", (uuid.uuid4(), tid, org, uid))
        return uid, mid

    delegator, del_mid = user("del")
    recipient, rcp_mid = user("rcp")
    set_context(conn, tid)
    role_id = uuid.uuid4()
    conn.execute("INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'owner','Owner','','active',false,now(),now())", (role_id, tid))
    perm = conn.execute("SELECT id FROM permissions WHERE code='organization.site.read'").fetchone()
    assert perm, "permission catalogue must be seeded in the migrated database"
    conn.execute("INSERT INTO role_permissions (id, tenant_id, role_id, permission_id, created_at) VALUES (%s,%s,%s,%s,now())", (uuid.uuid4(), tid, role_id, perm[0]))
    scope_id = uuid.uuid4()
    conn.execute("INSERT INTO access_scopes (id, tenant_id, organization_id, scope_type, include_descendants, label, created_at) VALUES (%s,%s,NULL,'tenant',false,'',now())", (scope_id, tid))
    assignment_id = uuid.uuid4()
    conn.execute("INSERT INTO role_assignments (id, tenant_id, membership_id, role_id, scope_id, status, effective_from, effective_to, assigned_by_id, reason, source, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'active',NULL,NULL,NULL,'','test',now(),now())", (assignment_id, tid, del_mid, role_id, scope_id))
    delegation_id = uuid.uuid4()
    conn.execute("INSERT INTO delegations (id, tenant_id, from_assignment_id, to_membership_id, status, effective_from, effective_to, reason, created_by_id, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now(),NULL,'d36a seed',%s,now(),now())", (delegation_id, tid, assignment_id, rcp_mid, delegator))
    return {
        "tenant": tid, "org": org, "delegator": delegator, "recipient": recipient,
        "assignment": assignment_id, "delegation": delegation_id,
    }


@pytest.fixture()
def seeded():
    admin = connect(MIGRATOR_URL)
    a = seed_tenant(admin, "d36aa")
    b = seed_tenant(admin, "d36ab")
    yield a, b
    for d in (a, b):
        set_context(admin, d["tenant"], d["org"])
        admin.execute("DELETE FROM delegations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM role_assignments WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM role_permissions WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM roles WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM access_scopes WHERE tenant_id=%s", (d["tenant"],))
        set_context(admin, d["tenant"])
        admin.execute("DELETE FROM organization_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenant_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM organizations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenants WHERE id=%s", (d["tenant"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["delegator"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["recipient"],))
    admin.close()


def run_inventory_as_app(*args):
    """Run the inventory command as mova_app (DATABASE_URL) in a subprocess."""

    env = dict(os.environ)
    env["DATABASE_URL"] = APP_URL
    env.pop("TEST_DATABASE_URL", None)
    # The parent pytest process may carry config.settings.test (SQLite
    # :memory:) in DJANGO_SETTINGS_MODULE; the subprocess must use the
    # development settings, which honour DATABASE_URL (mova_app).
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.dev"
    return subprocess.run(
        [sys.executable, "apps/api/manage.py", "inventory_legacy_delegations", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_app_role_without_context_sees_no_delegations(seeded):
    a, _b = seeded
    with connect(APP_URL) as app:
        set_context(app, None)
        assert app.execute("SELECT count(*) FROM delegations").fetchone()[0] == 0
        set_context(app, a["tenant"])
        assert app.execute("SELECT count(*) FROM delegations WHERE tenant_id=%s", (a["tenant"],)).fetchone()[0] == 1


def test_inventory_as_app_role_per_tenant_isolation(seeded):
    a, b = seeded
    result = run_inventory_as_app("--tenant-id", str(a["tenant"]), "--tenant-id", str(b["tenant"]))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["complete"] is True
    assert report["total"] == 2
    tenants = {t["tenant_id"]: t for t in report["tenants"]}
    assert tenants[str(a["tenant"])]["total"] == 1
    assert tenants[str(b["tenant"])]["total"] == 1
    by_id = {r["legacy_id"]: r for r in report["records"]}
    assert by_id[str(a["delegation"])]["tenant_id"] == str(a["tenant"])
    assert by_id[str(b["delegation"])]["tenant_id"] == str(b["tenant"])
    assert "open_ended_expiry" in by_id[str(a["delegation"])]["conversion_blockers"]
    assert "SHA-256:" in result.stderr

    only_a = run_inventory_as_app("--tenant-id", str(a["tenant"]))
    assert only_a.returncode == 0, only_a.stderr
    report_a = json.loads(only_a.stdout)
    assert report_a["total"] == 1
    assert str(b["tenant"]) not in only_a.stdout
    assert str(b["delegation"]) not in only_a.stdout


def test_inventory_as_app_role_without_tenant_ids_is_incomplete(seeded):
    result = run_inventory_as_app()
    assert result.returncode != 0
    assert "INCOMPLETE" in result.stderr
    report = json.loads(result.stdout)
    assert report["complete"] is False
    assert report["failures"]


def test_inventory_as_app_role_bogus_tenant_fails_loud(seeded):
    result = run_inventory_as_app("--tenant-id", str(uuid.uuid4()))
    assert result.returncode != 0
    report = json.loads(result.stdout)
    assert report["complete"] is False
    assert report["total"] == 0
    assert report["failures"]
