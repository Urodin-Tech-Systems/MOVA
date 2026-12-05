from __future__ import annotations

import pytest

from platform_core.audit.models import AuditEvent
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import TenantMembership, User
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
    TenantMembership.objects.create(tenant=tenant_a, user=user_a, role="owner")
    TenantMembership.objects.create(tenant=tenant_b, user=user_b, role="owner")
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
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_organization"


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
