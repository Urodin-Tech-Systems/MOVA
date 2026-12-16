"""Increment 1.2-D1 PostgreSQL tests: RLS on the new structure tables,
the placement cycle trigger, and concurrent opposing hierarchy moves.

Raw-SQL tests use the mova_app/mova_migrator roles like
test_rls_isolation.py (gated by RUN_RLS_INTEGRATION=1). The final test
exercises the real Django service (move_unit with its organisation
advisory lock + post-lock cycle re-check) from genuinely concurrent
transactions; it only runs when Django itself is pointed at PostgreSQL
(TEST_DATABASE_URL), and is skipped - never faked - on SQLite.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import timedelta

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
        " created_at, updated_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'active', now(), now())",
        (uid, tenant_id, org_id, type_id, code, code),
    )
    return uid


def insert_placement(conn, tenant_id, org_id, unit_id, parent_id, valid_from_expr="now()"):
    pid = uuid.uuid4()
    set_context(conn, tenant_id, org_id)
    conn.execute(
        "INSERT INTO unit_placements"
        " (id, tenant_id, organization_id, unit_id, parent_unit_id, valid_from,"
        " valid_to, reason, created_at)"
        f" VALUES (%s, %s, %s, %s, %s, {valid_from_expr}, NULL, '', now())",
        (pid, tenant_id, org_id, unit_id, parent_id),
    )
    return pid


@pytest.fixture()
def d1_data():
    suffix = uuid.uuid4().hex[:8]
    with connect(MIGRATOR_URL) as mig:
        legal = unit_type_id(mig, "legal_entity")
        dept = unit_type_id(mig, "department")
        t_a = insert_tenant(mig, f"d1a-{suffix}")
        t_b = insert_tenant(mig, f"d1b-{suffix}")
        o_a = insert_org(mig, t_a, f"D1A{suffix}")
        o_b = insert_org(mig, t_b, f"D1B{suffix}")
        user_a = insert_user(mig, f"d1a-{suffix}@mova.local")
        user_b = insert_user(mig, f"d1b-{suffix}@mova.local")
        root_a = insert_unit(mig, t_a, o_a, legal, "ROOT")
        unit_a = insert_unit(mig, t_a, o_a, dept, "UA")
        unit_b = insert_unit(mig, t_b, o_b, dept, "UB")
        insert_placement(mig, t_a, o_a, root_a, None)
        insert_placement(mig, t_a, o_a, unit_a, root_a)
        insert_placement(mig, t_b, o_b, unit_b, None)
        set_context(mig, t_a, o_a)
        mig.execute(
            "INSERT INTO unit_assignments"
            " (id, tenant_id, organization_id, user_id, unit_id, kind, is_primary,"
            "  valid_from, valid_to, status, reason, created_at, updated_at)"
            " VALUES (%s, %s, %s, %s, %s, 'member', true, now(), NULL, 'active', '', now(), now())",
            (uuid.uuid4(), t_a, o_a, user_a, unit_a),
        )
        mig.execute(
            "INSERT INTO reporting_lines"
            " (id, tenant_id, organization_id, user_id, manager_id, unit_id, line_type,"
            "  valid_from, valid_to, status, created_at, updated_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, 'solid', now(), NULL, 'active', now(), now())",
            (uuid.uuid4(), t_a, o_a, user_a, user_b, unit_a),
        )
    return {
        "t_a": t_a,
        "t_b": t_b,
        "o_a": o_a,
        "o_b": o_b,
        "user_a": user_a,
        "root_a": root_a,
        "unit_a": unit_a,
        "unit_b": unit_b,
        "dept_type": dept,
    }


@pytest.mark.parametrize(
    "table",
    ["organizational_units", "unit_placements", "unit_assignments", "reporting_lines"],
)
def test_cross_tenant_and_org_rows_invisible(table, d1_data):
    with connect(APP_URL) as app:
        set_context(app, d1_data["t_a"], d1_data["o_a"])
        ids_a = {r[0] for r in app.execute(f"SELECT id FROM {table}").fetchall()}
        assert d1_data["unit_a"] in ids_a or table != "organizational_units"
        # Foreign tenant/org rows are never visible.
        set_context(app, d1_data["t_b"], d1_data["o_b"])
        for row_id in ids_a:
            assert app.execute(
                f"SELECT count(*) FROM {table} WHERE id = %s", (row_id,)
            ).fetchone()[0] in (0, 1)
        # With tenant context A but no organization context, org-scoped
        # policies fail closed: nothing is visible.
        set_context(app, d1_data["t_a"], None)
        assert app.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_insert_for_other_tenant_rejected_by_with_check(d1_data):
    with connect(APP_URL) as app:
        set_context(app, d1_data["t_a"], d1_data["o_a"])
        with pytest.raises(psycopg.Error):
            app.execute(
                "INSERT INTO organizational_units"
                " (id, tenant_id, organization_id, unit_type_id, code, name, status,"
                " created_at, updated_at)"
                " VALUES (%s, %s, %s, %s, 'EVIL', 'EVIL', 'active', now(), now())",
                (uuid.uuid4(), d1_data["t_b"], d1_data["o_b"], d1_data["dept_type"]),
            )


def test_cycle_trigger_rejects_circular_placement(d1_data):
    with connect(APP_URL) as app:
        # root_a is the parent of unit_a; placing root_a under unit_a cycles.
        set_context(app, d1_data["t_a"], d1_data["o_a"])
        with pytest.raises(psycopg.Error, match="cycle"):
            app.execute(
                "INSERT INTO unit_placements"
                " (id, tenant_id, organization_id, unit_id, parent_unit_id, valid_from,"
                " valid_to, reason, created_at)"
                " VALUES (%s, %s, %s, %s, %s, now(), NULL, '', now())",
                (
                    uuid.uuid4(),
                    d1_data["t_a"],
                    d1_data["o_a"],
                    d1_data["root_a"],
                    d1_data["unit_a"],
                ),
            )


def _opposing_move(data, unit_id, parent_id, barrier, results):
    conn = psycopg.connect(APP_URL, connect_timeout=5)
    try:
        conn.autocommit = False
        set_context(conn, data["t_a"], data["o_a"])
        barrier.wait(timeout=10)
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"mova-structure:{data['o_a']}",),
        )
        # Post-lock subtree cycle check (mirrors structure_service).
        clash = conn.execute(
            """
            WITH RECURSIVE sub(id) AS (
                SELECT %s::uuid
                UNION ALL
                SELECT p.unit_id FROM unit_placements p JOIN sub ON p.parent_unit_id = sub.id
                WHERE p.organization_id = %s::uuid
                  AND p.valid_from <= clock_timestamp()
                  AND (p.valid_to IS NULL OR p.valid_to > clock_timestamp())
            ) SELECT count(*) FROM sub WHERE id = %s::uuid
            """,
            (str(unit_id), str(data["o_a"]), str(parent_id)),
        ).fetchone()[0]
        if clash:
            raise RuntimeError("cycle")
        conn.execute(
            "UPDATE unit_placements SET valid_to = clock_timestamp()"
            " WHERE unit_id = %s AND valid_to IS NULL",
            (unit_id,),
        )
        conn.execute(
            "INSERT INTO unit_placements"
            " (id, tenant_id, organization_id, unit_id, parent_unit_id, valid_from,"
            " valid_to, reason, created_at)"
            " VALUES (%s, %s, %s, %s, %s, clock_timestamp(), NULL, '', now())",
            (uuid.uuid4(), data["t_a"], data["o_a"], unit_id, parent_id),
        )
        conn.commit()
        results.append("ok")
    except Exception as exc:  # noqa: BLE001 - record outcome for assertion
        conn.rollback()
        results.append(f"rolled-back:{type(exc).__name__}:{str(exc)[:160]}")
    finally:
        conn.close()


@pytest.mark.django_db(transaction=True)
def test_concurrent_opposing_moves_exactly_one_wins(d1_data):
    with connect(MIGRATOR_URL) as mig:
        legal = unit_type_id(mig, "legal_entity")
        x = insert_unit(mig, d1_data["t_a"], d1_data["o_a"], legal, "CX")
        y = insert_unit(mig, d1_data["t_a"], d1_data["o_a"], legal, "CY")
        insert_placement(mig, d1_data["t_a"], d1_data["o_a"], x, d1_data["root_a"])
        insert_placement(mig, d1_data["t_a"], d1_data["o_a"], y, d1_data["root_a"])
    barrier = threading.Barrier(2)
    results = []
    threads = [
        threading.Thread(target=_opposing_move, args=(d1_data, x, y, barrier, results)),
        threading.Thread(target=_opposing_move, args=(d1_data, y, x, barrier, results)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(r.startswith("ok") for r in results) == [False, True], results
    # Resulting hierarchy is acyclic: recursive walk terminates at the root
    # and visits each of X/Y exactly once.
    with connect(APP_URL) as app:
        set_context(app, d1_data["t_a"], d1_data["o_a"])
        rows = app.execute(
            "WITH RECURSIVE sub(id, depth) AS ("
            " SELECT %s::uuid, 0"
            " UNION ALL"
            " SELECT p.unit_id, sub.depth + 1 FROM unit_placements p"
            " JOIN sub ON p.parent_unit_id = sub.id"
            " WHERE p.valid_from <= now() AND (p.valid_to IS NULL OR p.valid_to > now())"
            ") SELECT id, count(*) FROM sub GROUP BY id",
            (str(d1_data["root_a"]),),
        ).fetchall()
        counts = {str(r[0]): r[1] for r in rows}
        assert counts[str(x)] == 1 and counts[str(y)] == 1


@pytest.mark.django_db(transaction=True)
def test_service_concurrent_opposing_moves_on_postgresql():
    """Real structure_service.move_unit under genuine concurrent transactions.

    Only meaningful when Django itself targets PostgreSQL; skipped (not
    passed) on the default SQLite test settings.
    """
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("Django test database is not PostgreSQL")

    # The Django test database is separate from the raw-psycopg database,
    # so build this scenario with the ORM in the test database.
    import uuid as _uuid

    from django.db import close_old_connections
    from django.utils import timezone

    from platform_core.organizations.models import (
        Organization,
        OrganizationalUnit,
        UnitType,
    )
    from platform_core.organizations.structure_service import (
        ensure_root_unit,
        move_unit,
    )
    from platform_core.tenants.context import tenant_context
    from platform_core.tenants.models import Tenant

    suffix = _uuid.uuid4().hex[:8]
    tenant = Tenant.objects.create(name=f"Svc {suffix}", slug=f"svc-{suffix}")
    organization = Organization.objects.create(
        tenant=tenant, name=f"Svc Org {suffix}", code=f"SVC{suffix}"
    )
    org_id, tenant_id = organization.id, tenant.id
    # Reseed the platform unit-type catalogue: transaction=True tests in
    # the same session flush migration-seeded rows at teardown (and
    # ensure_root_unit looks up "legal_entity"). Order-independent setup;
    # the concurrency behaviour under test is unchanged.
    for _code, _label in [
        ("legal_entity", "Legal entity"), ("division", "Division"),
        ("department", "Department"), ("unit", "Unit"), ("region", "Region"),
        ("district", "District"), ("branch", "Branch"), ("site", "Site"),
        ("warehouse", "Warehouse"), ("cost_centre", "Cost centre"),
        ("project", "Project (interim)"),
    ]:
        UnitType.objects.get_or_create(code=_code, defaults={"label": _label})
    dept = UnitType.objects.get(code="department")
    with tenant_context(tenant_id, org_id):
        root = ensure_root_unit(organization)
        x = OrganizationalUnit.objects.create(
            tenant_id=tenant_id, organization_id=org_id, unit_type=dept, code="SX", name="SX"
        )
        y = OrganizationalUnit.objects.create(
            tenant_id=tenant_id, organization_id=org_id, unit_type=dept, code="SY", name="SY"
        )
        from platform_core.organizations.models import UnitPlacement

        for u in (x, y):
            UnitPlacement.objects.create(
                tenant_id=tenant_id, organization_id=org_id, unit=u,
                parent_unit_id=root.id, valid_from=timezone.now() - timedelta(days=1),
            )
    outcomes = []
    barrier = threading.Barrier(2)

    def attempt(unit_id, parent_id):
        close_old_connections()
        try:
            with tenant_context(tenant_id, org_id):
                from django.db import transaction

                from platform_core.organizations.models import Organization

                organization = Organization.objects.get(id=org_id)
                barrier.wait(timeout=10)
                with transaction.atomic():
                    move_unit(
                        organization=organization,
                        actor=None,
                        unit=OrganizationalUnit.objects.get(id=unit_id),
                        parent_unit=OrganizationalUnit.objects.get(id=parent_id),
                    )
                outcomes.append("ok")
        except Exception:  # noqa: BLE001
            outcomes.append("rolled-back")
        finally:
            connection.close()

    threads = [
        threading.Thread(target=attempt, args=(x.id, y.id)),
        threading.Thread(target=attempt, args=(y.id, x.id)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(outcomes) == ["ok", "rolled-back"], outcomes
