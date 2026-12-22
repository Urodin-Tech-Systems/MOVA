# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D4.2 PostgreSQL evidence for schema-version and workflow insert guards."""

from __future__ import annotations

import os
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
    conn.execute(
        "INSERT INTO organizations (id, tenant_id, name, code, status, created_at, updated_at)"
        " VALUES (%s,%s,%s,%s,'active',now(),now())",
        (org, tid, prefix, f"{prefix.upper()}_{suffix}"),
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
    version = uuid.uuid4()
    conn.execute(
        "INSERT INTO workflow_versions"
        " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
        " schema_version, status, published_by_id, published_at, activated_by_id,"
        " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
        " VALUES (%s,%s,%s,%s,1,'{\"schema_version\": 1, \"stages\": []}'::jsonb,"
        " 1, 'draft',NULL,NULL,NULL,NULL,NULL,NULL,1,now(),now())",
        (version, tid, org, definition),
    )
    return {
        "tenant": tid,
        "org": org,
        "actor": actor,
        "definition": definition,
        "version": version,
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
    a = seed_tenant(admin, "d42a")
    b = seed_tenant(admin, "d42b")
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


def test_schema_version_column_is_present_and_rls_remains_enforced(seeded):
    a, b = seeded
    with connect(APP_URL) as app:
        columns = {
            row[0]
            for row in app.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name='workflow_versions'"
            ).fetchall()
        }
        assert "schema_version" in columns
        set_context(app, a["tenant"], a["org"])
        assert app.execute(
            "SELECT schema_version FROM workflow_versions WHERE id=%s",
            (a["version"],),
        ).fetchone() == (1,)
        assert app.execute(
            "SELECT count(*) FROM workflow_versions WHERE id=%s",
            (b["version"],),
        ).fetchone()[0] == 0
        set_context(app, a["tenant"], None)
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0
        set_context(app, None, a["org"])
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0
        set_context(app, a["tenant"], b["org"])
        assert app.execute("SELECT count(*) FROM workflow_versions").fetchone()[0] == 0


def test_database_constraints_require_positive_schema_version_for_validated(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        draft = uuid.uuid4()
        app.execute(
            "INSERT INTO workflow_versions"
            " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
            " schema_version, status, published_by_id, published_at, activated_by_id,"
            " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
            " VALUES (%s,%s,%s,%s,2,'{\"schema_version\": 1, \"stages\": []}'::jsonb,"
            " NULL, 'draft',NULL,NULL,NULL,NULL,NULL,NULL,1,now(),now())",
            (draft, a["tenant"], a["org"], a["definition"]),
        )
        with pytest.raises(psycopg.Error):
            app.execute("UPDATE workflow_versions SET status='validated' WHERE id=%s", (draft,))
        assert app.execute(
            "SELECT status, schema_version FROM workflow_versions WHERE id=%s",
            (draft,),
        ).fetchone() == ("draft", None)
        with pytest.raises(psycopg.Error):
            app.execute("UPDATE workflow_versions SET schema_version=0 WHERE id=%s", (draft,))
        assert app.execute(
            "SELECT schema_version FROM workflow_versions WHERE id=%s", (draft,)
        ).fetchone() == (None,)
        app.execute(
            "UPDATE workflow_versions SET schema_version=1, status='validated' WHERE id=%s",
            (draft,),
        )
        assert app.execute(
            "SELECT status, schema_version FROM workflow_versions WHERE id=%s",
            (draft,),
        ).fetchone() == ("validated", 1)


def test_schema_version_is_immutable_after_publication_activation_and_retirement(seeded):
    a, _ = seeded
    with connect(APP_URL) as app:
        set_context(app, a["tenant"], a["org"])
        version_id = a["version"]
        _publish(app, version_id)
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute("UPDATE workflow_versions SET schema_version=2 WHERE id=%s", (version_id,))
        assert app.execute(
            "SELECT status, schema_version FROM workflow_versions WHERE id=%s",
            (version_id,),
        ).fetchone() == ("published", 1)
        app.execute(
            "UPDATE workflow_versions SET status='active', activated_at=now() WHERE id=%s",
            (version_id,),
        )
        with pytest.raises(psycopg.Error, match="immutable"):
            app.execute("UPDATE workflow_versions SET schema_version=2 WHERE id=%s", (version_id,))
        assert app.execute(
            "SELECT status, schema_version FROM workflow_versions WHERE id=%s",
            (version_id,),
        ).fetchone() == ("active", 1)
        app.execute(
            "UPDATE workflow_versions SET status='retired', retired_at=now() WHERE id=%s",
            (version_id,),
        )
        with pytest.raises(psycopg.Error, match="immutable|cannot be reactivated"):
            app.execute("UPDATE workflow_versions SET schema_version=2 WHERE id=%s", (version_id,))
        assert app.execute(
            "SELECT status, schema_version FROM workflow_versions WHERE id=%s",
            (version_id,),
        ).fetchone() == ("retired", 1)


def test_database_insert_guards_reject_mismatched_ownership_and_non_draft_versions(seeded):
    a, b = seeded
    with connect(MIGRATOR_URL) as admin:
        set_context(admin, a["tenant"], a["org"])
        with pytest.raises(psycopg.Error, match="organization must belong to its tenant"):
            admin.execute(
                "INSERT INTO workflow_definitions"
                " (id, tenant_id, organization_id, code, domain, transaction_type, name,"
                " description, status, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,'procurement','requisition','Bad tenant','',"
                " 'active',1,now(),now())",
                (uuid.uuid4(), a["tenant"], b["org"], f"BAD_ORG_{uuid.uuid4().hex[:8]}"),
            )
        with pytest.raises(psycopg.Error, match="ownership must match"):
            admin.execute(
                "INSERT INTO workflow_versions"
                " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
                " schema_version, status, published_by_id, published_at, activated_by_id,"
                " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,80,'{\"schema_version\":1,\"stages\":[]}'::jsonb,"
                " 1,'draft',NULL,NULL,NULL,NULL,NULL,NULL,1,now(),now())",
                (uuid.uuid4(), a["tenant"], a["org"], b["definition"]),
            )
        with pytest.raises(psycopg.Error, match="must be created as drafts"):
            admin.execute(
                "INSERT INTO workflow_versions"
                " (id, tenant_id, organization_id, definition_id, sequence, configuration,"
                " schema_version, status, published_by_id, published_at, activated_by_id,"
                " activated_at, retired_by_id, retired_at, version, created_at, updated_at)"
                " VALUES (%s,%s,%s,%s,81,'{\"schema_version\":1,\"stages\":[]}'::jsonb,"
                " 1,'active',NULL,now(),NULL,now(),NULL,NULL,1,now(),now())",
                (uuid.uuid4(), a["tenant"], a["org"], a["definition"]),
            )
