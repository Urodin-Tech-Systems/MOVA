# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D4.1 PostgreSQL evidence for workflow definition FORCE RLS and lifecycle guards.

Raw psycopg tests against the real migrated database as the mova_app runtime
role: tenant/organization RLS visibility, missing-context fail-closed behaviour,
WITH CHECK denial, definition-code/active-version constraints, published
version immutability, retired non-reactivation and concurrent activation.
Gated like the other PostgreSQL security tests by RUN_RLS_INTEGRATION=1.
"""

from __future__ import annotations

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

if not RUN_RLS or not APP_URL or not MIGRATOR_URL:
    pytest.skip(
        "Requires RUN_RLS_INTEGRATION=1 with DATABASE_URL/MIGRATION_DATABASE_URL",
        allow_module_level=True,
    )


def connect(url):
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def set_context(conn, tenant_id=None, organization_id=None):
    conn.execute(
        "SELECT set_config('app.current_tenant', %s, false)",
        (str(tenant_id) if tenant_id else "",),
    )
    conn.execute(
        "SELECT set_config('app.current_organization', %s, false)",
        (str(organization_id) if organization_id else "",),
    )


def seed_tenant(conn, prefix):
    suffix = uuid.uuid4().hex[:8]
    tid = uuid.uuid4()
    set_context(conn, tid)
    conn.execute(
        "INSERT INTO tenants (id, name, slug, status, created_at, updated_at)"
        " VALUES (%s,%s,%s,'active',now(),now())",
        (tid, prefix, f"{prefix}-{suffix}"),
    )
    org = uuid.uuid4()
    org2 = uuid.uuid4()
    for oid, code in ((org, f"{prefix.upper()}1{suffix}"), (org2, f"{prefix.upper()}2{suffix}")):
        conn.execute(
            "INSERT INTO organizations (id, tenant_id, name, code, status, created_at, updated_at)"
            " VALUES (%s,%s,%s,%s,'active',now(),now())",
            (oid, tid, code, code),
        )
    actor = uuid.uuid4()
    conn.execute(
        "INSERT INTO users (id, password, last_login, is_superuser, email, full_name,"
        " is_active, is_staff, date_joined)"
        " VALUES (%s,'',NULL,false,%s,%s,true,false,now())",
        (actor, f"{prefix}-{suffix}@mova.local", prefix),
    )
    set_context(conn, tid, org)
    definition = uuid.uuid4()
    conn.execute(
        "INSERT INTO workflow_definitions"
        " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
        " description, status, version, created_at, updated_at)"
        " VALUES (%s,%s,%s,%s,'procurement','requisition','Approval','', 'active',1,now(),now())",
        (definition, tid, org, f"{prefix.upper()}_ROUTE_{suffix}"),
    )
    other_definition = uuid.uuid4()
    conn.execute(
        "INSERT INTO workflow_definitions"
        " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
        " description, status, version, created_at, updated_at)"
        " VALUES (%s,%s,%s,%s,'procurement','requisition','Other','', 'active',1,now(),now())",
        (other_definition, tid, org, f"{prefix.upper()}_OTHER_{suffix}"),
    )
    versions = []
    for sequence in (1, 2):
        vid = uuid.uuid4()
        conn.execute(
            "INSERT INTO workflow_versions"
            " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
            " schema_version, status, published_by_id, published_at, activated_by_id,"
            " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
            " VALUES (%s,%s,%s,%s,%s,'{\"schema_version\": 1, \"stages\": []}'::jsonb,"
            " 1, 'draft',NULL,NULL,NULL,NULL,NULL,NULL,1,now(),now())",
            (vid, tid, org, definition, sequence),
        )
        versions.append(vid)
    return {
        "tenant": tid,
        "org": org,
        "org2": org2,
        "actor": actor,
        "definition": definition,
        "other_definition": other_definition,
        "versions": versions,
    }


def cleanup_tenant(conn, data):
    tid = data["tenant"]
    set_context(conn, tid, data["org"])
    conn.execute("ALTER TABLE workflow_versions DISABLE TRIGGER trg_wfversion_lifecycle_guard")
    try:
        conn.execute("DELETE FROM workflow_versions WHERE tenant_id=%s", (tid,))
        conn.execute("DELETE FROM workflow_definitions WHERE tenant_id=%s", (tid,))
    finally:
        conn.execute("ALTER TABLE workflow_versions ENABLE TRIGGER trg_wfversion_lifecycle_guard")
    set_context(conn, tid)
    conn.execute("DELETE FROM organizations WHERE tenant_id=%s", (tid,))
    conn.execute("DELETE FROM tenants WHERE id=%s", (tid,))
    conn.execute("DELETE FROM users WHERE id=%s", (data["actor"],))


@pytest.fixture()
def seeded():
    admin = connect(MIGRATOR_URL)
    a = seed_tenant(admin, "d41a")
    b = seed_tenant(admin, "d41b")
    try:
        yield a, b
    finally:
        cleanup_tenant(admin, a)
        cleanup_tenant(admin, b)
        admin.close()


def _publish(conn, version_id):
    conn.execute(
        "UPDATE workflow_versions SET status='validated' WHERE id=%s", (version_id,)
    )
    conn.execute(
        "UPDATE workflow_versions SET status='published', published_at=now() WHERE id=%s",
        (version_id,),
    )


def test_force_rls_enabled_on_workflow_tables(seeded):
    with connect(APP_URL) as app:
        rows = app.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
            " WHERE relname IN ('workflow_definitions','workflow_versions')"
        ).fetchall()
    status = {name: (rls, force) for name, rls, force in rows}
    assert status["workflow_definitions"] == (True, True)
    assert status["workflow_versions"] == (True, True)


def test_rls_isolates_tenant_and_organization_and_fails_closed(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        assert app.execute(
            "SELECT count(*) FROM workflow_definitions WHERE id=%s", (a["definition"],)
        ).fetchone()[0] == 1
        assert app.execute(
            "SELECT count(*) FROM workflow_definitions WHERE id=%s", (b["definition"],)
        ).fetchone()[0] == 0
        assert app.execute(
            "SELECT count(*) FROM workflow_versions WHERE tenant_id=%s", (a["tenant"],)
        ).fetchone()[0] == 2
        assert app.execute(
            "SELECT count(*) FROM workflow_versions WHERE tenant_id=%s", (b["tenant"],)
        ).fetchone()[0] == 0

        # Missing organization context fails closed even with tenant context.
        set_context(app, a["tenant"], None)
        assert app.execute("SELECT count(*) FROM workflow_definitions").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0
        # Missing tenant context fails closed.
        set_context(app, None, a["org"])
        assert app.execute("SELECT count(*) FROM workflow_definitions").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0
        set_context(app, None, None)
        assert app.execute("SELECT count(*) FROM workflow_definitions").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0
        # A context for another organization sees none of tenant A's rows.
        set_context(app, a["tenant"], a["org2"])
        assert app.execute("SELECT count(*) FROM workflow_definitions").fetchone()[0] == 0


def test_with_check_rejects_cross_tenant_and_cross_organization_insert(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO workflow_definitions"
                " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
                " description, status, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,'procurement','requisition','Evil','', 'active',1,now(),now())",
                (uuid.uuid4(), b["tenant"], b["org"], f"EVIL_{uuid.uuid4().hex[:8]}"),
            )
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO workflow_definitions"
                " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
                " description, status, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,'procurement','requisition','Evil org','', 'active',1,now(),now())",
                (uuid.uuid4(), a["tenant"], a["org2"], f"EVIL_{uuid.uuid4().hex[:8]}"),
            )
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO workflow_versions"
                " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
                " schema_version, status, published_by_id, published_at, activated_by_id,"
                " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,99,'{}'::jsonb,"
                " NULL, 'draft',NULL,NULL,NULL,NULL,NULL,NULL,1,now(),now())",
                (uuid.uuid4(), b["tenant"], b["org"], b["definition"]),
            )


def test_definition_code_and_active_version_uniqueness_enforced_by_db(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO workflow_definitions"
                " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
                " description, status, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,(SELECT code FROM workflow_definitions WHERE id=%s),"
                " 'procurement','requisition','Duplicate','', 'active',1,now(),now())",
                (uuid.uuid4(), a["tenant"], a["org"], a["definition"]),
            )
        first, second = a["versions"]
        _publish(app, first)
        _publish(app, second)
        app.execute(
            "UPDATE workflow_versions SET status='active', activated_at=now() WHERE id=%s",
            (first,),
        )
        with pytest.raises(psycopg.Error):
            app.execute(
                "UPDATE workflow_versions SET status='active', activated_at=now() WHERE id=%s",
                (second,),
            )
        assert app.execute(
            "SELECT count(*) FROM workflow_versions WHERE definition_id=%s AND status='active'",
            (a["definition"],),
        ).fetchone()[0] == 1


def test_definition_ownership_trigger_rejects_organization_change(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        with pytest.raises(psycopg.Error, match="ownership is immutable"):
            app.execute(
                "UPDATE workflow_definitions SET organization_id=%s WHERE id=%s",
                (a["org2"], a["definition"]),
            )


def test_published_immutability_and_retired_non_reactivation_triggers(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        first = a["versions"][0]
        with pytest.raises(psycopg.Error, match="ownership is immutable"):
            app.execute(
                "UPDATE workflow_versions SET definition_id=%s WHERE id=%s",
                (a["other_definition"], first),
            )
        with pytest.raises(psycopg.Error, match="lifecycle transition"):
            app.execute(
                "UPDATE workflow_versions SET status='active', published_at=now(),"
                " activated_at=now() WHERE id=%s",
                (first,),
            )
        _publish(app, first)
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute(
                "UPDATE workflow_versions SET configuration='{\"schema_version\": 2}'::jsonb"
                " WHERE id=%s",
                (first,),
            )
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute(
                "UPDATE workflow_versions SET sequence=42 WHERE id=%s", (first,)
            )
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute(
                "UPDATE workflow_versions SET published_at=now() + interval '1 second'"
                " WHERE id=%s",
                (first,),
            )
        with pytest.raises(psycopg.Error, match="cannot be deleted"):
            app.execute("DELETE FROM workflow_versions WHERE id=%s", (first,))

        app.execute(
            "UPDATE workflow_versions SET status='active', activated_at=now() WHERE id=%s",
            (first,),
        )
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute(
                "UPDATE workflow_versions SET configuration='{}'::jsonb WHERE id=%s",
                (first,),
            )
        app.execute(
            "UPDATE workflow_versions SET status='retired', retired_at=now() WHERE id=%s",
            (first,),
        )
        for target in ("active", "published"):
            with pytest.raises(psycopg.Error, match="cannot be reactivated"):
                app.execute(
                    "UPDATE workflow_versions SET status=%s WHERE id=%s", (target, first)
                )
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute(
                "UPDATE workflow_versions SET sequence=43 WHERE id=%s", (first,)
            )
        with pytest.raises(psycopg.Error, match="cannot be deleted"):
            app.execute("DELETE FROM workflow_versions WHERE id=%s", (first,))


def _activate_worker(data, version_id, barrier, results):
    conn = psycopg.connect(APP_URL, connect_timeout=5)
    try:
        set_context(conn, data["tenant"], data["org"])
        barrier.wait(timeout=10)
        conn.execute(
            "UPDATE workflow_versions SET status='active', activated_at=now() WHERE id=%s",
            (version_id,),
        )
        conn.commit()
        results.append("ok")
    except Exception as exc:  # noqa: BLE001 - captured for assertion
        conn.rollback()
        results.append(f"error:{type(exc).__name__}")
    finally:
        conn.close()


def test_concurrent_activation_exactly_one_wins(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        for version_id in a["versions"]:
            _publish(app, version_id)
    barrier = threading.Barrier(2)
    results = []
    threads = [
        threading.Thread(
            target=_activate_worker, args=(a, version_id, barrier, results)
        )
        for version_id in a["versions"]
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(result == "ok" for result in results) == [False, True], results
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        assert app.execute(
            "SELECT count(*) FROM workflow_versions WHERE definition_id=%s AND status='active'",
            (a["definition"],),
        ).fetchone()[0] == 1
