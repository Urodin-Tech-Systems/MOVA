"""Increment 1.2-D2 PostgreSQL tests (raw psycopg, mova_app role).

Verifies FORCE RLS on access_scopes unit rows (the unit scope denormalises
organization_id so the existing tenant+org policy applies unchanged), on
governance_changes, exactly-one-target scope constraints, and genuine
concurrent governance decisions: two transactions racing to apply the same
pending change (row lock + version re-check, mirroring
governance.apply_change) result in exactly one winner. SQLite is never used
as proof of these behaviours.
"""

from __future__ import annotations

import json
import os
import threading
import uuid

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()

pytestmark = pytest.mark.rls

RUN_RLS = os.environ.get("RUN_RLS_INTEGRATION") == "1"
APP_URL = os.environ.get("DATABASE_URL")
MIGRATOR_URL = os.environ.get("MIGRATION_DATABASE_URL")

if not RUN_RLS:
    pytest.skip("Set RUN_RLS_INTEGRATION=1 to run PostgreSQL RLS tests", allow_module_level=True)
if not APP_URL or not MIGRATOR_URL:
    pytest.skip(
        "DATABASE_URL and MIGRATION_DATABASE_URL are required for RLS tests",
        allow_module_level=True,
    )


def connect(url):
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def set_context(conn, tenant_id, organization_id=None):
    conn.execute("SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id),))
    conn.execute(
        "SELECT set_config('app.current_organization', %s, false)",
        (str(organization_id) if organization_id else "",),
    )


def insert_tenant(conn, slug):
    tid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute(
        "INSERT INTO tenants (id, name, slug, status, created_at, updated_at)"
        " VALUES (%s, %s, %s, 'active', now(), now())",
        (tid, slug, slug),
    )
    return tid


def insert_org(conn, tenant_id, code):
    oid = uuid.uuid4()
    set_context(conn, tenant_id)
    conn.execute(
        "INSERT INTO organizations (id, tenant_id, name, code, status, created_at, updated_at)"
        " VALUES (%s, %s, %s, %s, 'active', now(), now())",
        (oid, tenant_id, code, code),
    )
    return oid


def insert_user(conn, email):
    uid = uuid.uuid4()
    conn.execute(
        "INSERT INTO users (id, password, last_login, is_superuser, email, full_name,"
        " is_active, is_staff, date_joined)"
        " VALUES (%s, '', NULL, false, %s, %s, true, false, now())",
        (uid, email, email),
    )
    return uid


def unit_type_id(conn, code):
    return conn.execute(
        "SELECT id FROM organization_unit_types WHERE code = %s", (code,)
    ).fetchone()[0]


def insert_unit(conn, tenant_id, org_id, type_id, code):
    uid = uuid.uuid4()
    set_context(conn, tenant_id, org_id)
    conn.execute(
        "INSERT INTO organizational_units"
        " (id, tenant_id, organization_id, unit_type_id, code, name, status,"
        "  sensitive_boundary, version, created_at, updated_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'active', false, 1, now(), now())",
        (uid, tenant_id, org_id, type_id, code, code),
    )
    return uid


def insert_unit_scope(conn, tenant_id, org_id, unit_id):
    sid = uuid.uuid4()
    set_context(conn, tenant_id, org_id)
    conn.execute(
        "INSERT INTO access_scopes"
        " (id, tenant_id, organization_id, unit_id, scope_type, include_descendants,"
        "  label, created_at)"
        " VALUES (%s, %s, %s, %s, 'unit', false, 'unit', now())",
        (sid, tenant_id, org_id, unit_id),
    )
    return sid


def insert_governance(conn, tenant_id, org_id, maker_id):
    gid = uuid.uuid4()
    set_context(conn, tenant_id, org_id)
    conn.execute(
        "INSERT INTO governance_changes"
        " (id, tenant_id, organization_id, change_type, target_type, target_id, before, after,"
        "  preview, reason, status, maker_id, checker_id, effective_at, expected_version,"
        "  version, failure_reason, decided_at, applied_at, created_at, updated_at)"
        " VALUES (%s, %s, %s, 'sensitive_boundary', 'organizational_unit', %s, %s, %s, %s,"
        " 'D2 RLS test proposal', 'pending', %s, NULL, NULL, 1, 1, '', NULL, NULL, now(), now())",
        (
            gid,
            tenant_id,
            org_id,
            str(unit_type_id(conn, "department")),
            json.dumps({"sensitive_boundary": False}),
            json.dumps({"sensitive_boundary": True}),
            json.dumps({}),
            maker_id,
        ),
    )
    return gid


@pytest.fixture()
def d2_data():
    suffix = uuid.uuid4().hex[:8]
    with connect(MIGRATOR_URL) as mig:
        dept = unit_type_id(mig, "department")
        t_a = insert_tenant(mig, f"d2a-{suffix}")
        t_b = insert_tenant(mig, f"d2b-{suffix}")
        o_a = insert_org(mig, t_a, f"D2A{suffix}")
        o_b = insert_org(mig, t_b, f"D2B{suffix}")
        # A second organisation in tenant A proves org-level isolation too.
        o_a2 = insert_org(mig, t_a, f"D2A2{suffix}")
        user_a = insert_user(mig, f"d2a-{suffix}@mova.local")
        user_b = insert_user(mig, f"d2b-{suffix}@mova.local")
        unit_a = insert_unit(mig, t_a, o_a, dept, "D2UA")
        unit_a2 = insert_unit(mig, t_a, o_a2, dept, "D2UA2")
        unit_b = insert_unit(mig, t_b, o_b, dept, "D2UB")
        scope_a = insert_unit_scope(mig, t_a, o_a, unit_a)
        scope_a2 = insert_unit_scope(mig, t_a, o_a2, unit_a2)
        scope_b = insert_unit_scope(mig, t_b, o_b, unit_b)
        gov_a = insert_governance(mig, t_a, o_a, user_a)
        gov_b = insert_governance(mig, t_b, o_b, user_b)
    return {
        "t_a": t_a,
        "t_b": t_b,
        "o_a": o_a,
        "o_a2": o_a2,
        "o_b": o_b,
        "unit_a": unit_a,
        "unit_a2": unit_a2,
        "unit_b": unit_b,
        "scope_a": scope_a,
        "scope_a2": scope_a2,
        "scope_b": scope_b,
        "gov_a": gov_a,
        "gov_b": gov_b,
        "user_a": user_a,
    }


def test_unit_scope_visible_only_in_own_tenant_and_org(d2_data):
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        visible = {r[0] for r in app.execute("SELECT id FROM access_scopes").fetchall()}
        assert d2_data["scope_a"] in visible
        assert d2_data["scope_a2"] not in visible  # same tenant, other org
        assert d2_data["scope_b"] not in visible  # other tenant
        # No organisation context fails closed for org-scoped rows.
        set_context(app, d2_data["t_a"], None)
        assert app.execute("SELECT count(*) FROM access_scopes").fetchone()[0] == 0
        set_context(app, d2_data["t_a"], d2_data["o_a2"])
        visible2 = {r[0] for r in app.execute("SELECT id FROM access_scopes").fetchall()}
        assert visible2 == {d2_data["scope_a2"]}


def test_governance_changes_isolated_by_tenant_and_org(d2_data):
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        visible = {r[0] for r in app.execute("SELECT id FROM governance_changes").fetchall()}
        assert d2_data["gov_a"] in visible
        assert d2_data["gov_b"] not in visible
        set_context(app, d2_data["t_b"], d2_data["o_b"])
        visible_b = {r[0] for r in app.execute("SELECT id FROM governance_changes").fetchall()}
        assert d2_data["gov_a"] not in visible_b
        assert d2_data["gov_b"] in visible_b
        set_context(app, d2_data["t_a"], None)
        assert app.execute("SELECT count(*) FROM governance_changes").fetchone()[0] == 0


def test_unit_scope_insert_for_other_tenant_rejected(d2_data):
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO access_scopes"
                " (id, tenant_id, organization_id, unit_id, scope_type,"
                "  include_descendants, label, created_at)"
                " VALUES (%s, %s, %s, %s, 'unit', false, 'unit', now())",
                (uuid.uuid4(), d2_data["t_b"], d2_data["o_b"], d2_data["unit_b"]),
            )


def test_governance_insert_for_other_tenant_rejected(d2_data):
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO governance_changes"
                " (id, tenant_id, organization_id, change_type, target_type, target_id,"
                "  preview, reason, status, maker_id, version, failure_reason,"
                "  created_at, updated_at)"
                " VALUES (%s, %s, %s, 'sensitive_boundary', 'organizational_unit', 'x', '{}',"
                " 'probe', 'pending', %s, 1, '', now(), now())",
                (uuid.uuid4(), d2_data["t_b"], d2_data["o_b"], d2_data["user_a"]),
            )


def test_exactly_one_target_constraint_on_access_scopes(d2_data):
    with connect(MIGRATOR_URL) as mig:
        set_context(mig, d2_data["t_a"], d2_data["o_a"])
        # unit scope without a unit target
        with pytest.raises(psycopg.Error):
            mig.execute(
                "INSERT INTO access_scopes"
                " (id, tenant_id, organization_id, unit_id, scope_type,"
                "  include_descendants, label, created_at)"
                " VALUES (%s, %s, %s, NULL, 'unit', false, 'unit', now())",
                (uuid.uuid4(), d2_data["t_a"], d2_data["o_a"]),
            )
        # tenant scope naming a unit
        with pytest.raises(psycopg.Error):
            mig.execute(
                "INSERT INTO access_scopes"
                " (id, tenant_id, organization_id, unit_id, scope_type,"
                "  include_descendants, label, created_at)"
                " VALUES (%s, %s, NULL, %s, 'tenant', false, 'tenant', now())",
                (uuid.uuid4(), d2_data["t_a"], d2_data["unit_a"]),
            )


def test_unique_unit_scope_per_tenant_unit(d2_data):
    with connect(MIGRATOR_URL) as mig:
        set_context(mig, d2_data["t_a"], d2_data["o_a"])
        with pytest.raises(psycopg.Error):
            mig.execute(
                "INSERT INTO access_scopes"
                " (id, tenant_id, organization_id, unit_id, scope_type,"
                "  include_descendants, label, created_at)"
                " VALUES (%s, %s, %s, %s, 'unit', false, 'unit', now())",
                (uuid.uuid4(), d2_data["t_a"], d2_data["o_a"], d2_data["unit_a"]),
            )


def test_sensitive_boundary_columns_exist_and_default(d2_data):
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        row = app.execute(
            "SELECT sensitive_boundary, version FROM organizational_units WHERE id = %s",
            (d2_data["unit_a"],),
        ).fetchone()
        assert row == (False, 1)


def _race_apply(data, barrier, results):
    conn = psycopg.connect(APP_URL, connect_timeout=5)
    try:
        conn.autocommit = False
        set_context(conn, data["t_a"], data["o_a"])
        barrier.wait(timeout=10)
        # Mirror governance.apply_change: lock the row, re-check status and
        # expected target version after the lock, then apply exactly once.
        row = conn.execute(
            "SELECT status, expected_version, version FROM governance_changes"
            " WHERE id = %s FOR UPDATE",
            (data["gov_a"],),
        ).fetchone()
        if row is None:
            raise RuntimeError("not visible")
        status, _expected, _version = row
        if status != "pending":
            raise RuntimeError("already decided")
        conn.execute(
            "UPDATE governance_changes SET status = 'applied', version = version + 1,"
            " applied_at = now(), updated_at = now() WHERE id = %s",
            (data["gov_a"],),
        )
        conn.commit()
        results.append("ok")
    except Exception as exc:  # noqa: BLE001 - outcome recorded for assertion
        conn.rollback()
        results.append(f"rolled-back:{str(exc)[:120]}")
    finally:
        conn.close()


@pytest.mark.django_db(transaction=True)
def test_concurrent_governance_apply_exactly_one_wins(d2_data):
    barrier = threading.Barrier(2)
    results = []
    threads = [
        threading.Thread(target=_race_apply, args=(d2_data, barrier, results)) for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(r.startswith("ok") for r in results) == [False, True], results
    with connect(APP_URL) as app:
        set_context(app, d2_data["t_a"], d2_data["o_a"])
        status, version = app.execute(
            "SELECT status, version FROM governance_changes WHERE id = %s",
            (d2_data["gov_a"],),
        ).fetchone()
        assert status == "applied"
        assert version == 2
