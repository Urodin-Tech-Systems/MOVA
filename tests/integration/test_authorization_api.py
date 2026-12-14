from __future__ import annotations

import pytest

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.authorization.models import (
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def access_data(db):
    tenant = Tenant.objects.create(name="Access Tenant", slug="access-tenant")
    organization = Organization.objects.create(
        tenant=tenant, name="Access Organization", code="ACCESS"
    )
    owner = User.objects.create_user(email="owner@mova.local", password="test-pass")
    member = User.objects.create_user(email="member@mova.local", password="test-pass")
    owner_membership = TenantMembership.objects.create(tenant=tenant, user=owner, role="owner")
    member_membership = TenantMembership.objects.create(tenant=tenant, user=member, role="member")
    OrganizationMembership.objects.create(
        tenant=tenant, organization=organization, user=owner, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant, organization=organization, user=member, role="member"
    )
    roles = ensure_system_roles(tenant)
    ensure_assignment(tenant, owner_membership, roles["owner"], scope_type="tenant")
    ensure_assignment(
        tenant,
        owner_membership,
        roles["owner"],
        scope_type="organization",
        organization=organization,
    )
    ensure_assignment(tenant, member_membership, roles["member"], scope_type="tenant")
    ensure_assignment(
        tenant,
        member_membership,
        roles["member"],
        scope_type="organization",
        organization=organization,
    )
    return {
        "tenant": tenant,
        "organization": organization,
        "owner": owner,
        "member": member,
        "owner_membership": owner_membership,
        "member_membership": member_membership,
        "roles": roles,
    }


def login(client, user):
    client.force_login(user)


def test_permission_catalogue_requires_authentication(client, access_data):
    assert client.get("/api/v1/permissions").status_code == 403

    login(client, access_data["member"])
    response = client.get("/api/v1/permissions")
    assert response.status_code == 200
    codes = {row["code"] for row in response.json()["results"]}
    assert "organization.site.create" in codes
    assert "platform.tenant.manage" in codes


def test_member_can_read_roles_but_not_create(client, access_data):
    login(client, access_data["member"])
    assert client.get("/api/v1/roles").status_code == 200

    response = client.post(
        "/api/v1/roles",
        data={
            "code": "custom",
            "name": "Custom",
            "permission_codes": ["organization.site.read"],
        },
        content_type="application/json",
    )

    assert response.status_code == 403


def test_owner_can_create_role_and_update_permissions(client, access_data):
    login(client, access_data["owner"])
    response = client.post(
        "/api/v1/roles",
        data={
            "code": "site-reader",
            "name": "Site reader",
            "permission_codes": ["organization.site.read"],
        },
        content_type="application/json",
    )

    assert response.status_code == 201
    role_id = response.json()["id"]
    assert response.json()["permission_codes"] == ["organization.site.read"]
    assert AuditEvent.objects.filter(
        tenant=access_data["tenant"], action="authorization.role.create"
    ).exists()

    # D2 (ADR-034): adding a sensitive permission is Tier-2 maker-checker.
    response = client.post(
        f"/api/v1/roles/{role_id}/permissions",
        data={
            "permission_codes": ["organization.site.read", "organization.site.create"],
            "reason": "Site administrators need create access.",
        },
        content_type="application/json",
    )
    assert response.status_code == 202
    change_id = response.json()["id"]
    assert RolePermission.objects.filter(role_id=role_id).count() == 1
    # Maker cannot approve their own proposal.
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
    )
    assert response.status_code == 403
    # An independent checker holding the same authority approves.
    checker = User.objects.create_user(email="checker@mova.local", password="test-pass")
    checker_membership = TenantMembership.objects.create(
        tenant=access_data["tenant"], user=checker, role="owner"
    )
    ensure_assignment(
        access_data["tenant"],
        checker_membership,
        access_data["roles"]["owner"],
        scope_type="tenant",
    )
    client.force_login(checker)
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["status"] == "applied"
    assert sorted(
        RolePermission.objects.filter(role_id=role_id).values_list("permission__code", flat=True)
    ) == [
        "organization.site.create",
        "organization.site.read",
    ]


def test_platform_permissions_cannot_be_assigned_to_tenant_role(client, access_data):
    login(client, access_data["owner"])

    response = client.post(
        "/api/v1/roles",
        data={
            "code": "platformish",
            "name": "Platformish",
            "permission_codes": ["platform.tenant.manage"],
        },
        content_type="application/json",
    )

    assert response.status_code == 400


def test_organization_role_rejects_tenant_wide_permissions(client, access_data):
    login(client, access_data["owner"])

    response = client.post(
        "/api/v1/roles",
        data={
            "code": "org-role",
            "name": "Org role",
            "organization_id": str(access_data["organization"].id),
            "permission_codes": ["authorization.role.read"],
        },
        content_type="application/json",
    )

    assert response.status_code == 400


def test_owner_can_manage_organization_role_with_explicit_context(client, access_data):
    login(client, access_data["owner"])
    organization_id = str(access_data["organization"].id)

    response = client.post(
        "/api/v1/roles",
        data={
            "code": "org-site-reader",
            "name": "Org site reader",
            "organization_id": organization_id,
            "permission_codes": ["organization.site.read"],
        },
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=organization_id,
    )

    assert response.status_code == 201
    role_id = response.json()["id"]
    assert response.json()["organization_id"] == organization_id

    response = client.get(
        "/api/v1/roles",
        HTTP_X_ORGANIZATION_ID=organization_id,
    )
    assert response.status_code == 200
    assert "org-site-reader" in {row["code"] for row in response.json()["results"]}

    response = client.post(
        f"/api/v1/roles/{role_id}/permissions",
        data={"permission_codes": ["organization.site.read"]},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=organization_id,
    )
    assert response.status_code == 200
    assert response.json()["permission_codes"] == ["organization.site.read"]


def test_owner_can_assign_and_revoke_role_with_audit(client, access_data):
    login(client, access_data["owner"])
    response = client.post(
        "/api/v1/assignments",
        data={
            "membership_id": str(access_data["member_membership"].id),
            "role_id": str(access_data["roles"]["owner"].id),
            "scope_type": "organization",
            "organization_id": str(access_data["organization"].id),
        },
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(access_data["organization"].id),
    )

    assert response.status_code == 201
    assignment_id = response.json()["id"]
    assignment = RoleAssignment.objects.get(id=assignment_id)
    assert assignment.source == "api"
    assert assignment.assigned_by == access_data["owner"]
    assert AuditEvent.objects.filter(
        tenant=access_data["tenant"], action="authorization.assignment.create"
    ).exists()

    response = client.post(
        f"/api/v1/assignments/{assignment_id}/revoke",
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(access_data["organization"].id),
    )
    assert response.status_code == 200
    assignment.refresh_from_db()
    assert assignment.status == RoleAssignment.Status.REVOKED
    assert AuditEvent.objects.filter(
        tenant=access_data["tenant"], action="authorization.assignment.revoke"
    ).exists()


def test_assignment_manage_cannot_escalate_to_owner(client, access_data):
    manager_role = Role.objects.create(
        tenant=access_data["tenant"],
        code="assignment-manager",
        name="Assignment manager",
    )
    for code in ["authorization.assignment.manage", "authorization.assignment.read"]:
        RolePermission.objects.create(
            tenant=access_data["tenant"],
            role=manager_role,
            permission=Permission.objects.get(code=code),
        )
    ensure_assignment(
        access_data["tenant"],
        access_data["member_membership"],
        manager_role,
        scope_type="tenant",
    )
    login(client, access_data["member"])

    response = client.post(
        "/api/v1/assignments",
        data={
            "membership_id": str(access_data["member_membership"].id),
            "role_id": str(access_data["roles"]["owner"].id),
            "scope_type": "tenant",
        },
        content_type="application/json",
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "privilege_escalation_blocked"


def test_role_manage_cannot_escalate_permissions(client, access_data):
    manager_role = Role.objects.create(
        tenant=access_data["tenant"],
        code="role-manager",
        name="Role manager",
    )
    for code in ["authorization.role.manage", "authorization.role.read"]:
        RolePermission.objects.create(
            tenant=access_data["tenant"],
            role=manager_role,
            permission=Permission.objects.get(code=code),
        )
    ensure_assignment(
        access_data["tenant"],
        access_data["member_membership"],
        manager_role,
        scope_type="tenant",
    )
    login(client, access_data["member"])

    response = client.post(
        "/api/v1/roles",
        data={
            "code": "escalated",
            "name": "Escalated",
            "permission_codes": ["organization.site.create"],
        },
        content_type="application/json",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "privilege_escalation_blocked"

    response = client.post(
        f"/api/v1/roles/{manager_role.id}/permissions",
        data={
            "permission_codes": [
                "authorization.role.manage",
                "authorization.role.read",
                "organization.site.create",
            ]
        },
        content_type="application/json",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "privilege_escalation_blocked"
    assert set(
        RolePermission.objects.filter(role=manager_role).values_list("permission__code", flat=True)
    ) == {"authorization.role.manage", "authorization.role.read"}


def test_member_cannot_create_site_but_owner_can(client, access_data):
    login(client, access_data["member"])
    response = client.post(
        "/api/v1/sites",
        data={"organization_id": str(access_data["organization"].id), "name": "N", "code": "N"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(access_data["organization"].id),
    )
    assert response.status_code == 403

    login(client, access_data["owner"])
    response = client.post(
        "/api/v1/sites",
        data={"name": "N", "code": "N"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(access_data["organization"].id),
    )
    assert response.status_code == 201


def test_org_context_is_explicit_for_commands(client, access_data):
    login(client, access_data["owner"])

    response = client.post(
        "/api/v1/sites",
        data={"name": "No org", "code": "NO-ORG"},
        content_type="application/json",
    )

    assert response.status_code == 403
