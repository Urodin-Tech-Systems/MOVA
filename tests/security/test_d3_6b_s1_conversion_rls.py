# ruff: noqa: E501 -- raw SQL statements are kept on single lines for review
"""D3.6b S1 PostgreSQL evidence for delegation_conversions.

Two layers, neither faked:
1. Raw psycopg as the restricted mova_app role against the migrated
   database: FORCE RLS tenant/org isolation for tenant-scoped and
   organization-bound conversion rows (gated on RUN_RLS_INTEGRATION=1).
2. Genuine Django-on-PostgreSQL concurrency tests (skipped unless the
   test database is PostgreSQL via TEST_DATABASE_URL): concurrent
   preparation of one legacy record yields exactly one active row;
   concurrent double-link is idempotent.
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


def _connect(url):
    import psycopg

    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def _set_context(conn, tenant_id=None, organization_id=None):
    conn.execute(
        "SELECT set_config('app.current_tenant', %s, false)", (str(tenant_id) if tenant_id else "",)
    )
    conn.execute(
        "SELECT set_config('app.current_organization', %s, false)",
        (str(organization_id) if organization_id else "",),
    )


CONV_COLS = "(id, tenant_id, organization_id, legacy_delegation_id, resulting_grant_id, source_assignment_id, scope_id, status, classification, conversion_blockers, fingerprint, fingerprint_payload, permission_codes, prepared_snapshot, prepared_by_id, reprep_attestation_by_id, reprep_attested_at, reprep_snapshot_sha256, linked_by_id, linked_at, correlation_id, status_reason, version, created_at, updated_at)"


def _insert_conversion(conn, tid, org_id, legacy_id, preparer_id, fingerprint):
    cid = uuid.uuid4()
    _set_context(conn, tid, org_id)
    conn.execute(
        f"INSERT INTO delegation_conversions {CONV_COLS} VALUES (%s,%s,%s,%s,NULL,NULL,NULL,'prepared','valid','[]',%s,'{{}}','[]','{{}}',%s,NULL,NULL,'',NULL,NULL,'','',1,now(),now())",
        (cid, tid, org_id, legacy_id, fingerprint, preparer_id),
    )
    return cid


def _insert_conversion_in_current_context(conn, tid, org_id, legacy_id, preparer_id, fingerprint):
    """Insert WITHOUT resetting context (denial tests preset the context)."""
    cid = uuid.uuid4()
    conn.execute(
        f"INSERT INTO delegation_conversions {CONV_COLS} VALUES (%s,%s,%s,%s,NULL,NULL,NULL,'prepared','valid','[]',%s,'{{}}','[]','{{}}',%s,NULL,NULL,'',NULL,NULL,'','',1,now(),now())",
        (cid, tid, org_id, legacy_id, fingerprint, preparer_id),
    )
    return cid


def _seed_tenant(admin, prefix):
    tid = uuid.uuid4()
    oid = uuid.uuid4()
    _set_context(admin, tid)
    admin.execute(
        "INSERT INTO tenants (id, name, slug, status, created_at, updated_at) VALUES (%s,%s,%s,'active',now(),now())",
        (tid, prefix, f"{prefix}-{uuid.uuid4().hex[:8]}"),
    )
    admin.execute(
        "INSERT INTO organizations (id, tenant_id, name, code, status, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now(),now())",
        (oid, tid, prefix, prefix.upper()[:3]),
    )

    def user(email):
        uid = uuid.uuid4()
        admin.execute(
            "INSERT INTO users (id, password, last_login, is_superuser, email, full_name, is_active, is_staff, date_joined) VALUES (%s,'',NULL,false,%s,%s,true,false,now())",
            (uid, email, email),
        )
        return uid

    delegator = user(f"{prefix}-del-{uuid.uuid4().hex[:8]}@mova.local")
    recipient = user(f"{prefix}-rcp-{uuid.uuid4().hex[:8]}@mova.local")

    def membership(uid):
        mid = uuid.uuid4()
        _set_context(admin, tid)
        admin.execute(
            "INSERT INTO tenant_memberships (id, tenant_id, user_id, role, is_active, created_at) VALUES (%s,%s,%s,'owner',true,now())",
            (mid, tid, uid),
        )
        return mid

    del_mid = membership(delegator)
    rcp_mid = membership(recipient)
    _set_context(admin, tid)
    role_id = uuid.uuid4()
    admin.execute(
        "INSERT INTO roles (id, tenant_id, organization_id, code, name, description, status, is_system, created_at, updated_at) VALUES (%s,%s,NULL,'owner','Owner','','active',false,now(),now())",
        (role_id, tid),
    )
    scope_id = uuid.uuid4()
    admin.execute(
        "INSERT INTO access_scopes (id, tenant_id, organization_id, scope_type, include_descendants, label, created_at) VALUES (%s,%s,NULL,'tenant',false,'',now())",
        (scope_id, tid),
    )
    assignment_id = uuid.uuid4()
    admin.execute(
        "INSERT INTO role_assignments (id, tenant_id, membership_id, role_id, scope_id, status, effective_from, effective_to, assigned_by_id, reason, source, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'active',NULL,NULL,NULL,'','test',now(),now())",
        (assignment_id, tid, del_mid, role_id, scope_id),
    )
    legacy_id = uuid.uuid4()
    admin.execute(
        "INSERT INTO delegations (id, tenant_id, from_assignment_id, to_membership_id, status, effective_from, effective_to, reason, created_by_id, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now()-interval '1 day',now()+interval '20 days','seed',%s,now(),now())",
        (legacy_id, tid, assignment_id, rcp_mid, delegator),
    )
    tenant_conv = _insert_conversion(admin, tid, None, legacy_id, delegator, "a" * 64)
    # Second legacy delegation for the org-bound row: the
    # uniq_active_conversion_per_legacy constraint forbids two active
    # conversions for one legacy record.
    legacy_id2 = uuid.uuid4()
    admin.execute(
        "INSERT INTO delegations (id, tenant_id, from_assignment_id, to_membership_id, status, effective_from, effective_to, reason, created_by_id, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now()-interval '1 day',now()+interval '20 days','seed',%s,now(),now())",
        (legacy_id2, tid, assignment_id, rcp_mid, delegator),
    )
    org_conv = _insert_conversion(admin, tid, oid, legacy_id2, delegator, "b" * 64)
    # A legacy record with no conversion, for denial tests whose only
    # expected failure is the RLS WITH CHECK policy.
    legacy_free = uuid.uuid4()
    admin.execute(
        "INSERT INTO delegations (id, tenant_id, from_assignment_id, to_membership_id, status, effective_from, effective_to, reason, created_by_id, created_at, updated_at) VALUES (%s,%s,%s,%s,'active',now()-interval '1 day',now()+interval '20 days','seed',%s,now(),now())",
        (legacy_free, tid, assignment_id, rcp_mid, delegator),
    )
    return {
        "tenant": tid,
        "org": oid,
        "delegator": delegator,
        "tenant_conv": tenant_conv,
        "org_conv": org_conv,
        "legacy_free": legacy_free,
    }


@pytest.fixture()
def seeded_rls():
    if not RUN_RLS or not APP_URL or not MIGRATOR_URL:
        pytest.skip("Requires RUN_RLS_INTEGRATION=1 with DATABASE_URL/MIGRATION_DATABASE_URL")
    admin = _connect(MIGRATOR_URL)
    a = _seed_tenant(admin, "s1a")
    b = _seed_tenant(admin, "s1b")
    yield a, b
    for d in (a, b):
        _set_context(admin, d["tenant"], d["org"])
        admin.execute("DELETE FROM delegation_conversions WHERE tenant_id=%s", (d["tenant"],))
        _set_context(admin, d["tenant"])
        admin.execute("DELETE FROM delegations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM role_assignments WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM roles WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM access_scopes WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenant_memberships WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM organizations WHERE tenant_id=%s", (d["tenant"],))
        admin.execute("DELETE FROM tenants WHERE id=%s", (d["tenant"],))
        admin.execute("DELETE FROM users WHERE id=%s", (d["delegator"],))
    admin.close()


def test_conversions_tenant_isolated_under_force_rls(seeded_rls):
    a, b = seeded_rls
    app = _connect(APP_URL)
    try:
        _set_context(app, a["tenant"])
        rows = {r[0] for r in app.execute("SELECT id FROM delegation_conversions").fetchall()}
        # Tenant-only context sees the tenant-scoped row, not the org-bound one,
        # and never tenant B rows.
        assert rows == {a["tenant_conv"]}
        _set_context(app, a["tenant"], a["org"])
        rows = {r[0] for r in app.execute("SELECT id FROM delegation_conversions").fetchall()}
        assert rows == {a["tenant_conv"], a["org_conv"]}
        _set_context(app, b["tenant"], a["org"])
        rows = {r[0] for r in app.execute("SELECT id FROM delegation_conversions").fetchall()}
        assert a["tenant_conv"] not in rows and a["org_conv"] not in rows
        _set_context(app)
        assert app.execute("SELECT count(*) FROM delegation_conversions").fetchone()[0] == 0
    finally:
        app.close()


def test_org_bound_conversion_requires_org_context_for_insert(seeded_rls):
    a, b = seeded_rls
    app = _connect(APP_URL)
    try:
        # Org-bound insert under tenant-only context denied by WITH CHECK.
        _set_context(app, a["tenant"])
        with pytest.raises(psycopg.Error):
            _insert_conversion_in_current_context(
                app, a["tenant"], a["org"], a["legacy_free"], a["delegator"], "c" * 64
            )
    finally:
        app.close()


def test_cross_tenant_conversion_insert_denied(seeded_rls):
    a, b = seeded_rls
    app = _connect(APP_URL)
    try:
        _set_context(app, a["tenant"])
        with pytest.raises(psycopg.Error):
            _insert_conversion_in_current_context(
                app, b["tenant"], None, b["legacy_free"], b["delegator"], "d" * 64
            )
        # Cross-tenant update probe affects nothing.
        cur = app.execute(
            "UPDATE delegation_conversions SET status_reason='x' WHERE tenant_id=%s", (b["tenant"],)
        )
        assert cur.rowcount == 0
    finally:
        app.close()


# --- genuine PostgreSQL concurrency (Django ORM, per-thread connections) ----


def _require_pg():
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("Django test database is not PostgreSQL")


@pytest.fixture()
def s1pg(transactional_db):
    _require_pg()
    from django.utils import timezone

    from platform_core.authorization.bootstrap import (
        ensure_assignment,
        ensure_scope,
        ensure_system_roles,
    )
    from platform_core.authorization.models import (
        AccessScope,
        Delegation,
        Permission,
        Role,
        RoleAssignment,
        RolePermission,
    )
    from platform_core.identity.models import OrganizationMembership, TenantMembership, User
    from platform_core.organizations.models import Organization
    from platform_core.tenants.models import Tenant

    tenant = Tenant.objects.create(name="S1 PG", slug="s1-pg")
    org = Organization.objects.create(tenant=tenant, name="S1 PG Org", code="S1PG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm

    delegator, delegator_tm = make_user("s1pg-delegator@mova.local")
    recipient, recipient_tm = make_user("s1pg-recipient@mova.local")
    operator, operator_tm = make_user("s1pg-operator@mova.local")
    roles = ensure_system_roles(tenant)
    ensure_assignment(tenant, operator_tm, roles["owner"], scope_type="tenant")
    scope = ensure_scope(tenant, AccessScope.ScopeType.TENANT)
    role = Role.objects.create(tenant=tenant, code="s1pg-std", name="std")
    RolePermission.objects.create(
        tenant=tenant, role=role, permission=Permission.objects.get(code="tenant.read")
    )
    assignment = RoleAssignment.objects.create(
        tenant=tenant,
        membership=delegator_tm,
        role=role,
        scope=scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    now = timezone.now()
    legacy = Delegation.objects.create(
        tenant=tenant,
        from_assignment=assignment,
        to_membership=recipient_tm,
        status=Delegation.Status.ACTIVE,
        effective_from=now - timedelta(days=1),
        effective_to=now + timedelta(days=20),
        reason="pg legacy",
    )
    return {
        "tenant": tenant,
        "org": org,
        "delegator": delegator,
        "delegator_tm": delegator_tm,
        "recipient": recipient,
        "recipient_tm": recipient_tm,
        "operator": operator,
        "std_assignment": assignment,
        "legacy": legacy,
    }


@pytest.mark.django_db(transaction=True)
def test_concurrent_prepare_yields_one_active_row(s1pg):
    from django.db import close_old_connections, connections

    from platform_core.authorization.conversion_service import prepare_conversion
    from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation
    from platform_core.authorization.models import DelegationConversion

    fingerprint = classify_one_legacy_delegation(
        tenant_id=s1pg["tenant"].id, legacy_id=s1pg["legacy"].id
    )["fingerprint"]
    results: list[str] = []
    errors: list[str] = []

    def worker():
        try:
            out = prepare_conversion(
                actor=s1pg["operator"],
                tenant=s1pg["tenant"],
                legacy_delegation_id=s1pg["legacy"].id,
                expected_fingerprint=fingerprint,
            )
            results.append(out["id"])
        except Exception as exc:  # noqa: BLE001 - recorded and asserted below
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    close_old_connections()
    active = DelegationConversion.objects.filter(
        legacy_delegation=s1pg["legacy"], status__in=["prepared", "linked"]
    )
    assert active.count() == 1, errors
    assert set(results) == {str(active.get().id)}


@pytest.mark.django_db(transaction=True)
def test_concurrent_double_link_idempotent(s1pg):
    from django.db import close_old_connections, connections

    from platform_core.authorization.conversion_service import link_grant, prepare_conversion
    from platform_core.authorization.delegation_service import create_grant
    from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation
    from platform_core.authorization.models import DelegationConversion, DelegationGrant

    fingerprint = classify_one_legacy_delegation(
        tenant_id=s1pg["tenant"].id, legacy_id=s1pg["legacy"].id
    )["fingerprint"]
    conv = prepare_conversion(
        actor=s1pg["operator"],
        tenant=s1pg["tenant"],
        legacy_delegation_id=s1pg["legacy"].id,
        expected_fingerprint=fingerprint,
    )
    serialized, _ = create_grant(
        actor=s1pg["delegator"],
        delegator_membership=s1pg["delegator_tm"],
        tenant=s1pg["tenant"],
        recipient_membership_id=s1pg["recipient_tm"].id,
        source_assignment_id=s1pg["std_assignment"].id,
        scope_type="tenant",
        permission_codes=["tenant.read"],
        reason="pg link",
        effective_from=s1pg["legacy"].effective_from,
        expires_at=s1pg["legacy"].effective_to,
    )
    grant_id = serialized["id"]
    results: list[str] = []
    errors: list[str] = []

    def worker():
        try:
            out = link_grant(
                actor=s1pg["operator"],
                tenant=s1pg["tenant"],
                conversion_id=conv["id"],
                grant_id=grant_id,
            )
            results.append(out["status"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    close_old_connections()
    conv_row = DelegationConversion.objects.get(id=conv["id"])
    assert conv_row.status == DelegationConversion.Status.LINKED
    assert str(conv_row.resulting_grant_id) == str(grant_id)
    assert DelegationConversion.objects.filter(status="linked").count() == 1
    grant = DelegationGrant.objects.get(id=grant_id)
    assert grant.status == DelegationGrant.Status.PENDING
    assert not errors, errors


@pytest.fixture()
def s1pgorg(transactional_db):
    _require_pg()
    from django.utils import timezone

    from platform_core.authorization.bootstrap import (
        ensure_assignment,
        ensure_scope,
        ensure_system_roles,
    )
    from platform_core.authorization.models import (
        AccessScope,
        Delegation,
        Permission,
        Role,
        RoleAssignment,
        RolePermission,
    )
    from platform_core.identity.models import OrganizationMembership, TenantMembership, User
    from platform_core.organizations.models import Organization
    from platform_core.tenants.models import Tenant

    tenant = Tenant.objects.create(name="S1 PG Org", slug="s1-pg-org")
    org = Organization.objects.create(tenant=tenant, name="S1 PG Org1", code="S1PGORG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm

    delegator, delegator_tm = make_user("s1pgorg-delegator@mova.local")
    recipient, recipient_tm = make_user("s1pgorg-recipient@mova.local")
    operator, operator_tm = make_user("s1pgorg-operator@mova.local")
    roles = ensure_system_roles(tenant)
    ensure_assignment(tenant, operator_tm, roles["owner"], scope_type="tenant")
    org_scope = ensure_scope(tenant, AccessScope.ScopeType.ORGANIZATION, org)
    role = Role.objects.create(tenant=tenant, code="s1pgorg-std", name="std")
    RolePermission.objects.create(
        tenant=tenant, role=role, permission=Permission.objects.get(code="tenant.read")
    )
    assignment = RoleAssignment.objects.create(
        tenant=tenant,
        membership=delegator_tm,
        role=role,
        scope=org_scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    # The evaluator credits tenant-scope assignments for tenant-level
    # permissions (tenant.read does not require organization context);
    # mirror the SQLite fixture where the delegator also holds the
    # tenant-scoped assignment. The legacy record and the converted
    # grant remain organization-bound via the assignment above.
    tenant_scope = ensure_scope(tenant, AccessScope.ScopeType.TENANT)
    RoleAssignment.objects.create(
        tenant=tenant,
        membership=delegator_tm,
        role=role,
        scope=tenant_scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    now = timezone.now()
    legacy = Delegation.objects.create(
        tenant=tenant,
        from_assignment=assignment,
        to_membership=recipient_tm,
        status=Delegation.Status.ACTIVE,
        effective_from=now - timedelta(days=1),
        effective_to=now + timedelta(days=20),
        reason="pg org legacy",
    )
    return {
        "tenant": tenant,
        "org": org,
        "delegator": delegator,
        "delegator_tm": delegator_tm,
        "recipient": recipient,
        "recipient_tm": recipient_tm,
        "operator": operator,
        "org_assignment": assignment,
        "legacy": legacy,
    }


@pytest.mark.django_db(transaction=True)
def test_org_bound_prepare_link_as_mova_app(s1pgorg):
    """F1 remediation evidence: org-bound prepare/link under the
    restricted mova_app role (SET ROLE on the disposable test DB),
    where FORCE RLS hides org-bound rows without org context."""
    from django.db import connection

    from platform_core.authorization.conversion_service import (
        ConversionError,
        link_grant,
        prepare_conversion,
    )
    from platform_core.authorization.delegation_service import create_grant
    from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation
    from platform_core.authorization.models import DelegationConversion, DelegationGrant

    org = s1pgorg["org"]
    fingerprint = classify_one_legacy_delegation(
        tenant_id=s1pgorg["tenant"].id,
        legacy_id=s1pgorg["legacy"].id,
        organization_id=org.id,
    )["fingerprint"]
    serialized, _ = create_grant(
        actor=s1pgorg["delegator"],
        delegator_membership=s1pgorg["delegator_tm"],
        tenant=s1pgorg["tenant"],
        recipient_membership_id=s1pgorg["recipient_tm"].id,
        source_assignment_id=s1pgorg["org_assignment"].id,
        scope_type="organization",
        organization_id=str(org.id),
        permission_codes=["tenant.read"],
        reason="pg org link",
        effective_from=s1pgorg["legacy"].effective_from,
        expires_at=s1pgorg["legacy"].effective_to,
    )
    grant_id = serialized["id"]
    with connection.cursor() as cur:
        cur.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mova_app"
        )
        cur.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mova_app")
    prepared = None
    try:
        with connection.cursor() as cur:
            cur.execute("SET ROLE mova_app")
        # Tenant-only context: org-bound source assignment is invisible
        # under FORCE RLS (the legacy row itself is existence-hidden),
        # so preparation must fail closed with no row.
        with pytest.raises(ConversionError) as exc:
            prepare_conversion(
                actor=s1pgorg["operator"],
                tenant=s1pgorg["tenant"],
                legacy_delegation_id=s1pgorg["legacy"].id,
                expected_fingerprint=fingerprint,
            )
        assert exc.value.code == "not_found"
        assert not DelegationConversion.objects.filter(
            legacy_delegation_id=s1pgorg["legacy"].id
        ).exists()
        prepared = prepare_conversion(
            actor=s1pgorg["operator"],
            tenant=s1pgorg["tenant"],
            legacy_delegation_id=s1pgorg["legacy"].id,
            expected_fingerprint=fingerprint,
            organization_id=str(org.id),
        )
        assert prepared["organization_id"] == str(org.id)
        linked = link_grant(
            actor=s1pgorg["operator"],
            tenant=s1pgorg["tenant"],
            conversion_id=prepared["id"],
            grant_id=grant_id,
            organization_id=str(org.id),
        )
        assert linked["status"] == DelegationConversion.Status.LINKED
    finally:
        with connection.cursor() as cur:
            cur.execute("RESET ROLE")
    conv = DelegationConversion.objects.get(id=prepared["id"])
    assert conv.status == DelegationConversion.Status.LINKED
    assert str(conv.organization_id) == str(org.id)
    grant = DelegationGrant.objects.get(id=grant_id)
    assert grant.status == DelegationGrant.Status.PENDING
