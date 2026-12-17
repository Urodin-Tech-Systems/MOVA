"""Increment 1.2-D3.3: DelegationGrant model + legacy inventory.

Foundation slice only: no evaluator/API consumes DelegationGrant yet.
SQLite proves application logic; PostgreSQL RLS evidence lives in
tests/security/test_d3_3_rls.py.
"""

from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_scope,
    ensure_system_roles,
)
from platform_core.authorization.legacy_inventory import classify_legacy_delegations
from platform_core.authorization.models import (
    AccessScope,
    Delegation,
    DelegationGrant,
    DelegationGrantPermission,
    Permission,
    Role,
    RoleAssignment,
)
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.organizations.structure_service import create_unit, ensure_root_unit
from platform_core.tenants.models import Tenant


@pytest.fixture()
def d33(db):
    # System unit types are seeded by a data migration; a transactional
    # flush from an earlier test module can remove them, so (re)seed
    # idempotently here (same pattern as the PostgreSQL fixtures).
    from platform_core.organizations.models import UnitType

    for code, label, can_contain, cost_bearing, is_location, is_system in (
        ("legal_entity", "Legal entity", True, True, False, True),
        ("division", "Division", True, True, False, True),
        ("department", "Department", True, True, False, True),
        ("unit", "Unit", True, True, False, True),
        ("region", "Region", True, False, True, True),
        ("district", "District", True, False, True, True),
        ("branch", "Branch", True, True, True, True),
        ("site", "Site", True, False, True, True),
        ("warehouse", "Warehouse", True, False, True, True),
        ("cost_centre", "Cost centre", False, True, False, True),
        ("project", "Project (interim)", True, True, False, True),
    ):
        UnitType.objects.update_or_create(
            code=code,
            defaults={
                "label": label,
                "can_contain": can_contain,
                "is_cost_bearing": cost_bearing,
                "is_location": is_location,
                "is_system": is_system,
            },
        )
    tenant = Tenant.objects.create(name="D33 Tenant", slug="d33-tenant")
    org = Organization.objects.create(tenant=tenant, name="D33 Org", code="D33ORG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm

    delegator, delegator_tm = make_user("d33-delegator@mova.local")
    recipient, recipient_tm = make_user("d33-recipient@mova.local")
    roles = ensure_system_roles(tenant)
    source_tenant = ensure_assignment(
        tenant, delegator_tm, roles["owner"], scope_type="tenant"
    )
    source_org = ensure_assignment(
        tenant, delegator_tm, roles["owner"], scope_type="organization", organization=org
    )
    root = ensure_root_unit(org)
    division = create_unit(
        organization=org, actor=delegator, code="DIV", name="Division",
        unit_type_code="division", parent_unit=root,
    )
    department = create_unit(
        organization=org, actor=delegator, code="DEPT", name="Department",
        unit_type_code="department", parent_unit=division,
    )
    source_unit = ensure_assignment(
        tenant, delegator_tm, roles["owner"], scope_type="unit", organization=org, unit=division
    )
    return {
        "tenant": tenant, "org": org,
        "delegator": delegator, "delegator_tm": delegator_tm,
        "recipient": recipient, "recipient_tm": recipient_tm,
        "roles": roles, "source_tenant": source_tenant,
        "source_org": source_org, "source_unit": source_unit,
        "root": root, "division": division, "department": department,
    }


def make_grant(data, **overrides):
    now = timezone.now()
    kwargs = {
        "tenant": data["tenant"],
        "delegator": data["delegator"],
        "delegator_membership": data["delegator_tm"],
        "recipient": data["recipient"],
        "recipient_membership": data["recipient_tm"],
        "source_assignment": data["source_tenant"],
        "scope": data["source_tenant"].scope,
        "effective_from": now,
        "expires_at": now + timedelta(days=30),
        "reason": "Leave cover",
        "created_by": data["delegator"],
    }
    kwargs.update(overrides)
    return DelegationGrant(**kwargs)


def add_permission(grant, code):
    return DelegationGrantPermission.objects.create(
        tenant=grant.tenant, grant=grant, permission=Permission.objects.get(code=code)
    )


# --- Model invariants -----------------------------------------------------

def test_valid_pending_grant_cleans_and_subset_validates(d33):
    grant = make_grant(d33)
    grant.full_clean()
    grant.save()
    add_permission(grant, "organization.site.read")
    grant.validate_permission_subset()
    assert grant.permission_codes() == ["organization.site.read"]
    assert grant.has_sensitive_permissions is False


def test_sensitive_permission_is_identifiable(d33):
    grant = make_grant(d33)
    grant.save()
    add_permission(grant, "organization.site.create")
    assert grant.has_sensitive_permissions is True


def test_self_delegation_rejected_in_clean_and_db(d33):
    grant = make_grant(d33, recipient=d33["delegator"], recipient_membership=d33["delegator_tm"])
    with pytest.raises(ValidationError):
        grant.full_clean()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DelegationGrant.objects.create(
                tenant=d33["tenant"], delegator=d33["delegator"],
                delegator_membership=d33["delegator_tm"], recipient=d33["delegator"],
                recipient_membership=d33["delegator_tm"],
                source_assignment=d33["source_tenant"], scope=d33["source_tenant"].scope,
                effective_from=timezone.now(),
                expires_at=timezone.now() + timedelta(days=1), reason="x",
            )


def test_scope_broader_than_source_rejected(d33):
    # Source is organization-scoped; tenant scope would broaden it.
    grant = make_grant(
        d33, source_assignment=d33["source_org"], scope=d33["source_tenant"].scope,
        organization=None,
    )
    with pytest.raises(ValidationError):
        grant.full_clean()
    # Source is unit-scoped (division); organization scope would broaden it.
    grant = make_grant(
        d33, source_assignment=d33["source_unit"], scope=d33["source_org"].scope,
        organization=d33["org"],
    )
    with pytest.raises(ValidationError):
        grant.full_clean()
    # Descendant unit is narrower: allowed.
    dept_scope = ensure_scope(d33["tenant"], "unit", unit=d33["department"])
    grant = make_grant(
        d33, source_assignment=d33["source_unit"], scope=dept_scope,
        organization=d33["org"],
    )
    grant.full_clean()


def test_mandatory_expiry_and_window_rules(d33):
    now = timezone.now()
    with pytest.raises(ValidationError):
        make_grant(d33, expires_at=None).full_clean()
    with pytest.raises(ValidationError):
        make_grant(d33, expires_at=now - timedelta(days=1)).full_clean()
    with pytest.raises(ValidationError):
        make_grant(d33, expires_at=now + timedelta(days=91)).full_clean()
    make_grant(d33, expires_at=now + timedelta(days=90)).full_clean()


def test_tenant_and_membership_consistency(d33):
    other = Tenant.objects.create(name="D33 Other", slug="d33-other")
    with pytest.raises(ValidationError):
        make_grant(d33, tenant=other).full_clean()
    # Source assignment of a different membership (recipient's) is not the
    # delegator's authority -> chaining/substitution rejected.
    recipient_assignment = ensure_assignment(
        d33["tenant"], d33["recipient_tm"], d33["roles"]["member"], scope_type="tenant"
    )
    with pytest.raises(ValidationError):
        make_grant(d33, source_assignment=recipient_assignment).full_clean()


def test_acceptance_consistency_rules(d33):
    # Active + acceptance required + not accepted -> invalid.
    with pytest.raises(ValidationError):
        make_grant(d33, status=DelegationGrant.Status.ACTIVE).full_clean()
    # Monitoring-style auto-activation (acceptance not required) is valid.
    make_grant(
        d33, status=DelegationGrant.Status.ACTIVE, acceptance_required=False
    ).full_clean()
    # D3.5 superseded D3.3's pending-not-accepted rule: an accepted grant
    # awaiting Tier-2 governance (or its effective window) legitimately
    # stays pending with acceptance recorded. The DB constraint now
    # requires acceptance for active grants instead (see authorization/0011).
    make_grant(d33, accepted_by=d33["recipient"], accepted_at=timezone.now()).full_clean()


def test_permission_subset_must_be_explicit_and_held(d33):
    grant = make_grant(d33)
    grant.save()
    with pytest.raises(ValidationError):
        grant.validate_permission_subset()  # empty subset
    ensure_permission_catalogue()
    empty_role = Role.objects.create(
        tenant=d33["tenant"], organization=d33["org"], code="d33-empty", name="Empty"
    )
    empty_assignment = ensure_assignment(
        d33["tenant"], d33["delegator_tm"], empty_role,
        scope_type="organization", organization=d33["org"],
    )
    grant2 = make_grant(
        d33, source_assignment=empty_assignment, scope=empty_assignment.scope,
        organization=d33["org"],
    )
    grant2.save()
    add_permission(grant2, "organization.site.read")
    with pytest.raises(ValidationError):
        grant2.validate_permission_subset()  # not held via source role


@pytest.mark.django_db(transaction=True)
def test_migration_reverses_and_reapplies(d33):
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    try:
        executor.migrate([("authorization", "0008_alter_governancechange_version_and_more")])
        tables = connection.introspection.table_names()
        assert "delegation_grants" not in tables
        executor = MigrationExecutor(connection)
        executor.migrate([("authorization", "0013_delegationconversion_rls")])
        assert "delegation_grants" in connection.introspection.table_names()
        assert "delegation_grant_permissions" in connection.introspection.table_names()
        assert "delegation_conversions" in connection.introspection.table_names()
    finally:
        # Restore the complete migration graph for tests that follow. S2
        # adds authorization.0014/0015 after the historical S1 target.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


# --- Legacy inventory -----------------------------------------------------

def _legacy(data, assignment, **overrides):
    kwargs = {
        "tenant": data["tenant"], "from_assignment": assignment,
        "to_membership": data["recipient_tm"], "created_by": data["delegator"],
    }
    kwargs.update(overrides)
    return Delegation.objects.create(**kwargs)


def _classifications_by_id(tenant_id):
    report = classify_legacy_delegations()
    return {
        r["legacy_id"]: r
        for r in report["records"]
        if r["tenant_id"] == str(getattr(tenant_id, "id", tenant_id))
    }, report


def test_inventory_empty_table(d33):
    report = classify_legacy_delegations()
    assert report["total"] == 0
    assert sum(report["counts"].values()) == 0


def test_inventory_classifies_every_category_read_only(d33):
    now = timezone.now()
    ensure_permission_catalogue()
    reader_role = Role.objects.create(
        tenant=d33["tenant"], code="d33-inv-reader", name="InvReader"
    )
    from platform_core.authorization.models import RolePermission

    RolePermission.objects.create(
        tenant=d33["tenant"], role=reader_role,
        permission=Permission.objects.get(code="organization.site.read"),
    )
    member_assignment = ensure_assignment(
        d33["tenant"], d33["delegator_tm"], reader_role, scope_type="tenant"
    )
    valid = _legacy(d33, member_assignment)
    sensitive = _legacy(d33, d33["source_tenant"])
    revoked = _legacy(d33, member_assignment, status=Delegation.Status.REVOKED)
    expired = _legacy(
        d33, member_assignment,
        effective_from=now - timedelta(days=10), effective_to=now - timedelta(days=1),
    )
    suspended_assignment = ensure_assignment(
        d33["tenant"], d33["delegator_tm"], d33["roles"]["member"],
        scope_type="organization", organization=d33["org"],
    )
    suspended_assignment.status = RoleAssignment.Status.SUSPENDED
    suspended_assignment.save(update_fields=["status"])
    invalid = _legacy(d33, suspended_assignment)
    self_scope = ensure_scope(d33["tenant"], "self")
    self_assignment = RoleAssignment.objects.create(
        tenant=d33["tenant"], membership=d33["delegator_tm"],
        role=d33["roles"]["member"], scope=self_scope,
    )
    ambiguous = _legacy(d33, self_assignment)
    empty_role = Role.objects.create(
        tenant=d33["tenant"], code="d33-inv-empty", name="EmptyInv"
    )
    empty_assignment = ensure_assignment(
        d33["tenant"], d33["delegator_tm"], empty_role, scope_type="tenant"
    )
    unsafe = _legacy(d33, empty_assignment)

    grant_count_before = DelegationGrant.objects.count()
    legacy_count_before = Delegation.objects.count()
    by_id, report = _classifications_by_id(d33["tenant"])
    assert by_id[str(valid.id)]["classification"] == "valid"
    assert by_id[str(sensitive.id)]["classification"] == "valid_requires_governance"
    assert by_id[str(revoked.id)]["classification"] == "revoked"
    assert by_id[str(expired.id)]["classification"] == "expired"
    assert by_id[str(invalid.id)]["classification"] == "invalid_source"
    assert "source_assignment_suspended" in by_id[str(invalid.id)]["reasons"]
    assert by_id[str(ambiguous.id)]["classification"] == "ambiguous"
    assert by_id[str(unsafe.id)]["classification"] == "unsafe_permission_set"
    for row in by_id.values():
        assert row["permission_codes"] is not None
        assert "@" not in json.dumps(row)  # no emails/personal data in export
    assert sum(report["counts"].values()) == report["total"] == 7
    # Read-only + repeatable: no rows created/changed, same records on rerun.
    assert DelegationGrant.objects.count() == grant_count_before
    assert Delegation.objects.count() == legacy_count_before
    by_id2, _ = _classifications_by_id(d33["tenant"])
    assert {k: v["classification"] for k, v in by_id.items()} == {
        k: v["classification"] for k, v in by_id2.items()
    }


def test_inventory_command_json_output(d33):
    _legacy(d33, d33["source_tenant"])
    out = StringIO()
    call_command("inventory_legacy_delegations", stdout=out)
    report = json.loads(out.getvalue())
    assert report["total"] == 1
    assert report["counts"]["valid_requires_governance"] == 1
    assert AccessScope.objects.exists()  # sanity: unrelated data untouched
