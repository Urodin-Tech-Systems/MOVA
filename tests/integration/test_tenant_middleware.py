from __future__ import annotations

import pytest

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization, Site
from platform_core.tenants.models import Tenant


@pytest.fixture()
def tenant_fixture(db):
    tenant_a = Tenant.objects.create(name="Alpha", slug="alpha")
    tenant_b = Tenant.objects.create(name="Beta", slug="beta")
    org_a = Organization.objects.create(tenant=tenant_a, name="Org A", code="A")
    org_b = Organization.objects.create(tenant=tenant_b, name="Org B", code="B")
    site_a = Site.objects.create(
        tenant=tenant_a, organization=org_a, name="Site A", code="A-01"
    )
    site_b = Site.objects.create(
        tenant=tenant_b, organization=org_b, name="Site B", code="B-01"
    )
    user_a = User.objects.create_user(email="a@mova.local", password="test-pass")
    user_b = User.objects.create_user(email="b@mova.local", password="test-pass")
    membership_a = TenantMembership.objects.create(
        tenant=tenant_a, user=user_a, role="owner"
    )
    membership_b = TenantMembership.objects.create(
        tenant=tenant_b, user=user_b, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant_a, organization=org_a, user=user_a, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant_b, organization=org_b, user=user_b, role="owner"
    )
    roles_a = ensure_system_roles(tenant_a)
    roles_b = ensure_system_roles(tenant_b)
    ensure_assignment(
        tenant_a, membership_a, roles_a["owner"], scope_type="tenant"
    )
    ensure_assignment(
        tenant_a,
        membership_a,
        roles_a["owner"],
        scope_type="organization",
        organization=org_a,
    )
    ensure_assignment(
        tenant_b, membership_b, roles_b["owner"], scope_type="tenant"
    )
    ensure_assignment(
        tenant_b,
        membership_b,
        roles_b["owner"],
        scope_type="organization",
        organization=org_b,
    )
    return {
        "tenant_a": tenant_a,
        "tenant_b": tenant_b,
        "org_a": org_a,
        "org_b": org_b,
        "site_a": site_a,
        "site_b": site_b,
        "user_a": user_a,
        "user_b": user_b,
    }


def test_user_sees_only_own_tenant_sites(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.get("/api/v1/sites")

    assert response.status_code == 200
    assert [row["id"] for row in response.json()["results"]] == [
        str(tenant_fixture["site_a"].id)
    ]


def test_client_tenant_header_cannot_select_foreign_tenant(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.get(
        "/api/v1/sites", HTTP_X_TENANT_ID=str(tenant_fixture["tenant_b"].id)
    )

    assert response.status_code == 403


def test_malformed_tenant_header_is_ignored(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.get("/api/v1/sites", HTTP_X_TENANT_ID="not-a-uuid")

    assert response.status_code == 200
    assert [row["id"] for row in response.json()["results"]] == [
        str(tenant_fixture["site_a"].id)
    ]


def test_suspended_tenant_cannot_be_selected(client, tenant_fixture):
    suspended = Tenant.objects.create(
        name="Suspended", slug="suspended", status=Tenant.Status.SUSPENDED
    )
    TenantMembership.objects.create(
        tenant=suspended, user=tenant_fixture["user_a"], role="owner"
    )
    client.force_login(tenant_fixture["user_a"])

    response = client.get("/api/v1/sites", HTTP_X_TENANT_ID=str(suspended.id))

    assert response.status_code == 403


def test_post_rejects_organization_from_another_tenant(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.post(
        "/api/v1/sites",
        data={
            "organization_id": str(tenant_fixture["org_b"].id),
            "name": "Cross tenant",
            "code": "X-01",
        },
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(tenant_fixture["org_b"].id),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_post_creates_site_audit_and_outbox_in_tenant(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.post(
        "/api/v1/sites",
        data={
            "organization_id": str(tenant_fixture["org_a"].id),
            "name": "New Site",
            "code": "NEW-01",
        },
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(tenant_fixture["org_a"].id),
    )

    assert response.status_code == 201
    assert Site.objects.filter(
        tenant=tenant_fixture["tenant_a"], code="NEW-01"
    ).exists()
    assert AuditEvent.objects.filter(
        tenant=tenant_fixture["tenant_a"], action="organization.site.create"
    ).exists()
    assert OutboxEvent.objects.filter(
        tenant=tenant_fixture["tenant_a"], event_type="organization.site.created"
    ).exists()


def test_malformed_organization_header_is_rejected(client, tenant_fixture):
    client.force_login(tenant_fixture["user_a"])

    response = client.get("/api/v1/sites", HTTP_X_ORGANIZATION_ID="not-a-uuid")

    assert response.status_code == 403


def test_multiple_organizations_require_explicit_selection(client, tenant_fixture):
    other_org = Organization.objects.create(
        tenant=tenant_fixture["tenant_a"], name="Org A2", code="A2"
    )
    OrganizationMembership.objects.create(
        tenant=tenant_fixture["tenant_a"],
        organization=other_org,
        user=tenant_fixture["user_a"],
        role="owner",
    )
    client.force_login(tenant_fixture["user_a"])

    assert client.get("/api/v1/sites").status_code == 403
    assert (
        client.get(
            "/api/v1/sites",
            HTTP_X_ORGANIZATION_ID=str(tenant_fixture["org_a"].id),
        ).status_code
        == 200
    )


def test_superuser_status_does_not_bypass_api_authorization(client, tenant_fixture):
    superuser = User.objects.create_superuser(
        email="superuser@mova.local", password="test-pass"
    )
    TenantMembership.objects.create(
        tenant=tenant_fixture["tenant_a"], user=superuser, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant_fixture["tenant_a"],
        organization=tenant_fixture["org_a"],
        user=superuser,
        role="owner",
    )
    client.force_login(superuser)

    response = client.get("/api/v1/sites")

    assert response.status_code == 403
