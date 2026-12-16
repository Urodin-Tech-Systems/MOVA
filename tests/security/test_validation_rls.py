# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""Internal Validation v0.1 PostgreSQL security layer.

Runs against the DISPOSABLE validation database seeded by
``validation_env up`` (never the development database). Uses the
restricted ``mova_app`` role under FORCE RLS. Gated on
RUN_VALIDATION_RLS=1 plus VALIDATION_ADMIN_DATABASE_URL (migrator) and
VALIDATION_APP_DATABASE_URL (mova_app) for the disposable database.
Skipped (never faked) when not configured.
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

RUN = os.environ.get("RUN_VALIDATION_RLS") == "1"
ADMIN_URL = os.environ.get("VALIDATION_ADMIN_DATABASE_URL")
APP_URL = os.environ.get("VALIDATION_APP_DATABASE_URL")

if not RUN or not ADMIN_URL or not APP_URL:
    pytest.skip(
        "Requires RUN_VALIDATION_RLS=1 with VALIDATION_*_DATABASE_URL (disposable DB)",
        allow_module_level=True,
    )


def connect(url):
    return psycopg.connect(url, autocommit=True, connect_timeout=10)


def set_context(conn, tenant_id=None, organization_id=None):
    conn.execute(
        "SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id) if tenant_id else "",)
    )
    conn.execute(
        "SELECT set_config('app.current_organization', %s, false)",
        (str(organization_id) if organization_id else "",),
    )


@pytest.fixture(scope="module")
def scenario():
    # Tenants/organizations are under FORCE RLS even for the migrator/owner,
    # so the admin connection must enter each tenant's context (the
    # scenario's deterministic tenant IDs mirror uid() in
    # tests/validation/scenarios/v1.py).
    ns = uuid.UUID("6d6f7661-7661-7661-7661-76616c696461")
    alpha_id = uuid.uuid5(ns, "validation-v1/tenant:alpha")
    beta_id = uuid.uuid5(ns, "validation-v1/tenant:beta")
    with connect(ADMIN_URL) as admin:
        set_context(admin, alpha_id)
        alpha = admin.execute("SELECT id FROM tenants WHERE slug='validation-alpha'").fetchone()
        set_context(admin, beta_id)
        beta = admin.execute("SELECT id FROM tenants WHERE slug='validation-beta'").fetchone()
        assert alpha and beta, (
            "Validation scenario not seeded; run: validation_env up (with MOVA_VALIDATION_ENV=1)"
        )
        set_context(admin, alpha_id)
        hq = admin.execute(
            "SELECT id FROM organizations WHERE tenant_id=%s AND code='VALHQ'", (alpha[0],)
        ).fetchone()[0]
        lab = admin.execute(
            "SELECT id FROM organizations WHERE tenant_id=%s AND code='VALLAB'", (alpha[0],)
        ).fetchone()[0]
        set_context(admin, beta_id)
        beta_org = admin.execute(
            "SELECT id FROM organizations WHERE tenant_id=%s AND code='BETAHQ'", (beta[0],)
        ).fetchone()[0]
        recipient = admin.execute(
            "SELECT id FROM users WHERE email='validation.recipient@validation.local'"
        ).fetchone()[0]
    return {
        "alpha": alpha[0],
        "beta": beta[0],
        "hq": hq,
        "lab": lab,
        "beta_org": beta_org,
        "recipient": recipient,
    }


def test_no_context_sees_nothing_as_app_role(scenario):
    with connect(APP_URL) as app:
        set_context(app, None)
        assert app.execute("SELECT count(*) FROM roles").fetchone()[0] == 0
        assert app.execute("SELECT count(*) FROM tenants").fetchone()[0] == 0


def test_tenant_isolation_as_app_role(scenario):
    with connect(APP_URL) as app:
        set_context(app, scenario["alpha"])
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id <> %s", (scenario["alpha"],)
            ).fetchone()[0]
            == 0
        )
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id=%s", (scenario["beta"],)
            ).fetchone()[0]
            == 0
        )
        assert (
            app.execute(
                "SELECT count(*) FROM role_assignments WHERE tenant_id=%s", (scenario["alpha"],)
            ).fetchone()[0]
            > 0
        )
        set_context(app, scenario["beta"])
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id=%s", (scenario["alpha"],)
            ).fetchone()[0]
            == 0
        )
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id=%s", (scenario["beta"],)
            ).fetchone()[0]
            > 0
        )


def test_organization_context_restricts_org_bound_roles(scenario):
    with connect(APP_URL) as app:
        set_context(app, scenario["alpha"], scenario["lab"])
        # HQ-bound custom roles are invisible under the LAB organization context.
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id=%s AND organization_id=%s",
                (scenario["alpha"], scenario["hq"]),
            ).fetchone()[0]
            == 0
        )
        set_context(app, scenario["alpha"], scenario["hq"])
        assert (
            app.execute(
                "SELECT count(*) FROM roles WHERE tenant_id=%s AND organization_id=%s",
                (scenario["alpha"], scenario["hq"]),
            ).fetchone()[0]
            > 0
        )


def test_cross_tenant_insert_rejected_as_app_role(scenario):
    with connect(APP_URL) as app:
        set_context(app, scenario["alpha"], scenario["hq"])
        with pytest.raises(errors.Error):
            app.execute(
                "INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'x-probe','X','', 'active', false, now(), now())",
                (uuid.uuid4(), scenario["beta"]),
            )


def test_audit_append_only_as_app_role(scenario):
    audit_id = uuid.uuid4()
    with connect(ADMIN_URL) as admin:
        set_context(admin, scenario["alpha"], scenario["hq"])
        admin.execute(
            "INSERT INTO audit_events (id, tenant_id, actor_id, acting_for_id, delegation_id, action, target_type, target_id, before, after, correlation_id, source, created_at) VALUES (%s,%s,%s,NULL,NULL,'validation.probe','site','',NULL,NULL,'','validation-test',now())",
            (audit_id, scenario["alpha"], scenario["recipient"]),
        )
    try:
        with connect(APP_URL) as app:
            set_context(app, scenario["alpha"], scenario["hq"])
            assert (
                app.execute(
                    "SELECT count(*) FROM audit_events WHERE id=%s", (audit_id,)
                ).fetchone()[0]
                == 1
            )
            with pytest.raises(errors.InsufficientPrivilege):
                app.execute("UPDATE audit_events SET action='tampered' WHERE id=%s", (audit_id,))
            with pytest.raises(errors.InsufficientPrivilege):
                app.execute("DELETE FROM audit_events WHERE id=%s", (audit_id,))
    finally:
        with connect(ADMIN_URL) as admin:
            set_context(admin, scenario["alpha"], scenario["hq"])
            admin.execute("DELETE FROM audit_events WHERE id=%s", (audit_id,))
