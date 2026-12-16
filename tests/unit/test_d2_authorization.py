"""Increment 1.2-D2: unit scopes, inheritance, sensitive boundaries.

Evaluator logic runs on the default test database. PostgreSQL/RLS and
concurrency claims live in tests/security/test_d2_rls.py and are never
inferred from these tests.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_scope,
    ensure_system_roles,
)
from platform_core.authorization.models import (
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.authorization.registry import PERMISSIONS, PermissionDefinition
from platform_core.authorization.services import (
    _scope_grant,
    evaluate_authorization,
    grantable_permission_codes,
)
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.organizations.structure_service import create_unit, ensure_root_unit
from platform_core.tenants.models import Tenant


def make_role(tenant, code, codes, organization=None):
    ensure_permission_catalogue()
    role = Role.objects.create(
        tenant=tenant, organization=organization, code=code, name=code.title()
    )
    for permission_code in codes:
        RolePermission.objects.create(
            tenant=tenant,
            role=role,
            permission=Permission.objects.get(code=permission_code),
        )
    return role


@pytest.fixture()
def d2(db):
    tenant = Tenant.objects.create(name="D2 Tenant", slug="d2-tenant")
    org = Organization.objects.create(tenant=tenant, name="D2 Org", code="D2ORG")
    org2 = Organization.objects.create(tenant=tenant, name="Other Org", code="D2OTHER")

    def make_user(email, role="member", orgs=(org,)):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role=role)
        oms = {}
        for o in orgs:
            oms[str(o.id)] = OrganizationMembership.objects.create(
                tenant=tenant, organization=o, user=user, role=role
            )
        return user, tm, oms

    owner, owner_tm, owner_oms = make_user("d2-owner@mova.local", "owner")
    member, member_tm, member_oms = make_user("d2-member@mova.local", "member")
    roles = ensure_system_roles(tenant)
    ensure_assignment(tenant, owner_tm, roles["owner"], scope_type="tenant")
    root = ensure_root_unit(org)
    division = create_unit(
        organization=org,
        actor=owner,
        code="DIV",
        name="Division",
        unit_type_code="division",
        parent_unit=root,
    )
    department = create_unit(
        organization=org,
        actor=owner,
        code="DEPT",
        name="Department",
        unit_type_code="department",
        parent_unit=division,
    )
    team = create_unit(
        organization=org,
        actor=owner,
        code="TEAM",
        name="Team",
        unit_type_code="unit",
        parent_unit=department,
    )
    other_root = ensure_root_unit(org2)
    reader = make_role(
        tenant,
        "site-reader",
        ["organization.site.read", "organization.structure.read"],
        organization=org,
    )
    sensitive_role = make_role(
        tenant, "site-creator", ["organization.site.create"], organization=org
    )
    return {
        "tenant": tenant,
        "org": org,
        "org2": org2,
        "owner": owner,
        "owner_tm": owner_tm,
        "owner_oms": owner_oms,
        "member": member,
        "member_tm": member_tm,
        "member_oms": member_oms,
        "roles": roles,
        "reader": reader,
        "sensitive_role": sensitive_role,
        "root": root,
        "division": division,
        "department": department,
        "team": team,
        "other_root": other_root,
    }


def evaluate(data, user, tm, oms, permission, organization=None, target_unit=None):
    organization = organization or data["org"]
    return evaluate_authorization(
        user=user,
        permission_code=permission,
        tenant=data["tenant"],
        organization=organization,
        membership=tm,
        organization_membership=oms.get(str(organization.id)),
        target_unit=target_unit,
    )


def assign_unit(data, tm, role, unit):
    scope = ensure_scope(data["tenant"], "unit", unit=unit)
    return RoleAssignment.objects.create(
        tenant=data["tenant"], membership=tm, role=role, scope=scope
    )


def test_registry_inheritance_classification():
    for definition in PERMISSIONS.values():
        if definition.is_sensitive or definition.is_platform:
            assert definition.inheritance == "none", definition.code
        elif definition.is_read_only:
            assert definition.inheritance == "read", definition.code
        else:
            assert definition.inheritance == "manage", definition.code
    assert PERMISSIONS["audit.read"].inheritance == "none"
    assert PERMISSIONS["organization.structure.manage"].inheritance == "none"
    assert PERMISSIONS["organization.site.create"].inheritance == "none"
    assert PERMISSIONS["organization.site.read"].inheritance == "read"


def test_exact_and_inherited_read_access(d2):
    assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"], "organization.site.read")
    exact = evaluate(*args, target_unit=d2["division"])
    assert exact.allowed and exact.inherited is False
    inherited = evaluate(*args, target_unit=d2["team"])
    assert inherited.allowed and inherited.inherited is True
    assert inherited.source_kind == "direct"
    assert not evaluate(*args, target_unit=d2["root"]).allowed
    # No server-resolved target: unit scope never grants.
    assert not evaluate(*args).allowed


def test_sensitive_permission_never_inherits(d2):
    assign_unit(d2, d2["member_tm"], d2["sensitive_role"], d2["division"])
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"], "organization.site.create")
    assert evaluate(*args, target_unit=d2["division"]).allowed
    assert not evaluate(*args, target_unit=d2["team"]).allowed


def test_scope_grant_manage_policy_matrix(d2):
    """No current non-sensitive manage code exists; exercise Tier-3 policy
    semantics directly (manage permits manage-class only, never reads)."""
    scope = ensure_scope(d2["tenant"], "unit", unit=d2["division"])
    manage_def = PermissionDefinition(
        "example.manage",
        "example",
        "Example manage",
        requires_organization=True,
        inheritance="manage",
    )
    read_def = PermissionDefinition(
        "example.read",
        "example",
        "Example read",
        requires_organization=True,
        inheritance="manage",
    )
    allowed, exact, inherited, _, _ = _scope_grant(
        scope, manage_def, d2["org"].id, d2["team"], timezone.now()
    )
    assert allowed and inherited and not exact
    allowed, _, _, _, _ = _scope_grant(scope, read_def, d2["org"].id, d2["team"], timezone.now())
    assert not allowed  # manage does not grant distinct read codes


def test_unit_scope_cannot_cross_organization(d2):
    assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    decision = evaluate_authorization(
        user=d2["member"],
        permission_code="organization.site.read",
        tenant=d2["tenant"],
        organization=d2["org"],
        membership=d2["member_tm"],
        organization_membership=d2["member_oms"][str(d2["org"].id)],
        target_unit=d2["other_root"],
    )
    assert not decision.allowed


def test_retired_scope_unit_does_not_widen(d2):
    assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    d2["division"].status = OrganizationalUnit.Status.RETIRED
    d2["division"].save(update_fields=["status"])
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"], "organization.site.read")
    assert not evaluate(*args, target_unit=d2["division"]).allowed
    assert not evaluate(*args, target_unit=d2["team"]).allowed


def test_suspended_and_expired_assignments_denied(d2):
    assignment = assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"], "organization.site.read")
    assignment.status = RoleAssignment.Status.SUSPENDED
    assignment.save(update_fields=["status"])
    assert not evaluate(*args, target_unit=d2["team"]).allowed
    assignment.status = RoleAssignment.Status.ACTIVE
    assignment.effective_to = timezone.now() - timedelta(seconds=1)
    assignment.save(update_fields=["status", "effective_to"])
    assert not evaluate(*args, target_unit=d2["team"]).allowed


def test_reporting_line_grants_nothing(d2):
    ReportingLine.objects.create(
        tenant=d2["tenant"],
        organization=d2["org"],
        user=d2["member"],
        manager=d2["owner"],
        unit=d2["team"],
        valid_from=timezone.now(),
    )
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"], "organization.site.create")
    assert not evaluate(*args, target_unit=d2["team"]).allowed


def test_sensitive_boundary_blocks_inherited_sensitive_reach(d2):
    # Sensitive codes already classify as inheritance=none; boundary
    # enforcement is defence-in-depth in the evaluator. Exercise it with
    # a hypothetical Tier-3 sensitive+read definition crossed by a boundary.
    d2["department"].sensitive_boundary = True
    d2["department"].save(update_fields=["sensitive_boundary"])
    scope = ensure_scope(d2["tenant"], "unit", unit=d2["division"])
    sensitive_read = PermissionDefinition(
        "example.sensitive.read",
        "example",
        "Sensitive read",
        requires_organization=True,
        is_sensitive=True,
        inheritance="read",
    )
    allowed, _, inherited, boundary_ids, blocked = _scope_grant(
        scope, sensitive_read, d2["org"].id, d2["team"], timezone.now()
    )
    assert inherited and blocked and not allowed
    assert str(d2["department"].id) in boundary_ids
    # Exact grant at/below the boundary still works.
    exact_scope = ensure_scope(d2["tenant"], "unit", unit=d2["department"])
    allowed, exact, _, _, _ = _scope_grant(
        exact_scope, sensitive_read, d2["org"].id, d2["department"], timezone.now()
    )
    assert allowed and exact


def test_boundary_does_not_block_tenant_or_org_scopes(d2):
    d2["department"].sensitive_boundary = True
    d2["department"].save(update_fields=["sensitive_boundary"])
    # Owner holds org+tenant scopes: unaffected by the boundary.
    decision = evaluate(
        d2,
        d2["owner"],
        d2["owner_tm"],
        d2["owner_oms"],
        "organization.site.create",
        target_unit=d2["team"],
    )
    assert decision.allowed


def test_grantable_unit_scoped_is_target_bounded(d2):
    assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    # No target: unit holdings excluded from org-wide grantable set.
    assert "organization.site.read" not in grantable_permission_codes(
        user=d2["member"],
        tenant=d2["tenant"],
        membership=d2["member_tm"],
        organization=d2["org"],
    )
    # With a descendant target, read inheritance counts.
    assert "organization.site.read" in grantable_permission_codes(
        user=d2["member"],
        tenant=d2["tenant"],
        membership=d2["member_tm"],
        organization=d2["org"],
        target_unit=d2["team"],
    )


def test_multiple_assignments_union(d2):
    assign_unit(d2, d2["member_tm"], d2["reader"], d2["division"])
    assign_unit(d2, d2["member_tm"], d2["sensitive_role"], d2["team"])
    args = (d2, d2["member"], d2["member_tm"], d2["member_oms"])
    assert evaluate(*args, "organization.site.read", target_unit=d2["team"]).allowed
    assert evaluate(*args, "organization.site.create", target_unit=d2["team"]).allowed
    assert not evaluate(*args, "organization.site.create", target_unit=d2["department"]).allowed
