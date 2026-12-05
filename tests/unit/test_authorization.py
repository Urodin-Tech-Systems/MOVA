from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.authorization.models import Delegation
from platform_core.authorization.services import (
    evaluate_authorization,
    grantable_permission_codes,
)
from platform_core.identity.models import (
    OrganizationMembership,
    PlatformAdminAssignment,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def authorization_data(db):
    tenant = Tenant.objects.create(name="Tenant", slug="tenant")
    organization = Organization.objects.create(tenant=tenant, name="Org", code="ORG")
    other_organization = Organization.objects.create(
        tenant=tenant, name="Other Org", code="OTHER"
    )
    owner = User.objects.create_user(email="owner@mova.local", password="test-pass")
    member = User.objects.create_user(email="member@mova.local", password="test-pass")
    outsider = User.objects.create_user(
        email="outsider@mova.local", password="test-pass"
    )
    owner_membership = TenantMembership.objects.create(
        tenant=tenant, user=owner, role="owner"
    )
    member_membership = TenantMembership.objects.create(
        tenant=tenant, user=member, role="member"
    )
    TenantMembership.objects.create(tenant=tenant, user=outsider, role="member")
    owner_org = OrganizationMembership.objects.create(
        tenant=tenant, organization=organization, user=owner, role="owner"
    )
    member_org = OrganizationMembership.objects.create(
        tenant=tenant, organization=organization, user=member, role="member"
    )
    roles = ensure_system_roles(tenant)
    owner_assignment = ensure_assignment(
        tenant,
        owner_membership,
        roles["owner"],
        scope_type="organization",
        organization=organization,
    )
    ensure_assignment(
        tenant, member_membership, roles["member"], scope_type="organization",
        organization=organization,
    )
    return {
        "tenant": tenant,
        "organization": organization,
        "other_organization": other_organization,
        "owner": owner,
        "member": member,
        "outsider": outsider,
        "owner_membership": owner_membership,
        "member_membership": member_membership,
        "owner_org": owner_org,
        "member_org": member_org,
        "owner_assignment": owner_assignment,
        "roles": roles,
    }


def evaluate(data, user, permission, organization=None, membership=None, org_membership=None):
    return evaluate_authorization(
        user=user,
        permission_code=permission,
        tenant=data["tenant"],
        organization=organization,
        membership=membership,
        organization_membership=org_membership,
    )


def test_owner_can_read_and_create_site_in_organization(authorization_data):
    data = authorization_data
    assert evaluate(
        data, data["owner"], "organization.site.read", data["organization"],
        data["owner_membership"], data["owner_org"],
    ).allowed
    assert evaluate(
        data, data["owner"], "organization.site.create", data["organization"],
        data["owner_membership"], data["owner_org"],
    ).allowed


def test_member_can_read_but_not_create(authorization_data):
    data = authorization_data
    assert evaluate(
        data, data["member"], "organization.site.read", data["organization"],
        data["member_membership"], data["member_org"],
    ).allowed
    assert not evaluate(
        data, data["member"], "organization.site.create", data["organization"],
        data["member_membership"], data["member_org"],
    ).allowed


def test_organization_action_requires_active_organization_membership(authorization_data):
    data = authorization_data
    decision = evaluate(
        data, data["owner"], "organization.site.read", data["organization"],
        data["owner_membership"], None,
    )
    assert not decision.allowed
    assert decision.reason == "organization_membership_required"


def test_assignment_does_not_cross_organization_boundary(authorization_data):
    data = authorization_data
    decision = evaluate(
        data, data["owner"], "organization.site.read", data["other_organization"],
        data["owner_membership"], data["owner_org"],
    )
    assert not decision.allowed


def test_superuser_without_role_is_denied(authorization_data):
    data = authorization_data
    superuser = User.objects.create_superuser(
        email="root@mova.local", password="test-pass"
    )
    superuser_membership = TenantMembership.objects.create(
        tenant=data["tenant"], user=superuser, role="owner"
    )
    superuser_org = OrganizationMembership.objects.create(
        tenant=data["tenant"],
        organization=data["organization"],
        user=superuser,
        role="owner",
    )
    decision = evaluate(
        data, superuser, "organization.site.create", data["organization"],
        superuser_membership, superuser_org,
    )
    assert not decision.allowed
    assert decision.reason == "permission_not_granted"


def test_expired_assignment_is_denied(authorization_data):
    data = authorization_data
    data["owner_assignment"].effective_to = timezone.now() - timedelta(seconds=1)
    data["owner_assignment"].save(update_fields=["effective_to"])
    decision = evaluate(
        data, data["owner"], "organization.site.read", data["organization"],
        data["owner_membership"], data["owner_org"],
    )
    assert not decision.allowed


def test_delegation_grants_source_permissions(authorization_data):
    data = authorization_data
    delegation = Delegation.objects.create(
        tenant=data["tenant"],
        from_assignment=data["owner_assignment"],
        to_membership=data["member_membership"],
        created_by=data["owner"],
    )
    assert delegation.status == "active"
    assert evaluate(
        data, data["member"], "organization.site.read", data["organization"],
        data["member_membership"], data["member_org"],
    ).allowed
    # The member still does not inherit a write permission absent from the source?
    # The owner source does include write, so the delegated member does inherit it.
    assert evaluate(
        data, data["member"], "organization.site.create", data["organization"],
        data["member_membership"], data["member_org"],
    ).allowed


def test_platform_admin_is_explicit_and_not_superuser_based(authorization_data):
    data = authorization_data
    platform = User.objects.create_user(email="platform@mova.local", password="test-pass")
    PlatformAdminAssignment.objects.create(
        user=platform, role=PlatformAdminAssignment.Role.PLATFORM_ADMIN
    )
    assert evaluate(data, platform, "platform.tenant.manage").allowed
    assert not evaluate(data, platform, "organization.site.create", data["organization"],
                        data["owner_membership"], data["owner_org"]).allowed

    support = User.objects.create_user(email="support@mova.local", password="test-pass")
    PlatformAdminAssignment.objects.create(
        user=support, role=PlatformAdminAssignment.Role.SUPPORT
    )
    assert evaluate(data, support, "platform.support.access").allowed
    assert not evaluate(data, support, "platform.tenant.manage").allowed


def test_grantable_permissions_prevent_escalation(authorization_data):
    data = authorization_data
    assert "organization.site.create" in grantable_permission_codes(
        user=data["owner"],
        tenant=data["tenant"],
        membership=data["owner_membership"],
        organization=data["organization"],
    )
    assert "organization.site.create" not in grantable_permission_codes(
        user=data["member"],
        tenant=data["tenant"],
        membership=data["member_membership"],
        organization=data["organization"],
    )


def test_tenant_scope_assignment_cannot_be_created_from_another_tenant(
    authorization_data,
):
    data = authorization_data
    other_tenant = Tenant.objects.create(name="Other", slug="other")
    other_membership = TenantMembership.objects.create(
        tenant=other_tenant, user=data["owner"], role="owner"
    )
    assert not evaluate(
        data, data["owner"], "tenant.read", None, other_membership, None
    ).allowed
