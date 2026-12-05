from __future__ import annotations

import pytest
from django.test import Client

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def auth_fixture(db):
    tenant = Tenant.objects.create(name="Auth Tenant", slug="auth-tenant")
    organization = Organization.objects.create(
        tenant=tenant, name="Auth Organization", code="AUTH"
    )
    user = User.objects.create_user(
        email="auth@mova.local", password="correct-password", full_name="Auth User"
    )
    membership = TenantMembership.objects.create(
        tenant=tenant, user=user, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant, organization=organization, user=user, role="owner"
    )
    roles = ensure_system_roles(tenant)
    ensure_assignment(tenant, membership, roles["owner"], scope_type="tenant")
    ensure_assignment(
        tenant,
        membership,
        roles["owner"],
        scope_type="organization",
        organization=organization,
    )
    return {
        "tenant": tenant,
        "organization": organization,
        "user": user,
        "membership": membership,
    }


def csrf_token(client) -> str:
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_session_sets_csrf_cookie_for_anonymous(client):
    response = client.get("/api/v1/auth/session")

    assert response.status_code == 200
    assert response.json()["authenticated"] is False
    assert "csrftoken" in response.cookies
    assert response.json()["csrf_token"]


def test_login_requires_csrf(auth_fixture):
    client = Client(enforce_csrf_checks=True)
    response = client.post(
        "/api/v1/auth/login",
        data={"email": "auth@mova.local", "password": "correct-password"},
        content_type="application/json",
    )

    assert response.status_code == 403
    assert "CSRF" in response.json()["error"]["message"]


def test_login_session_context_and_logout(auth_fixture):
    client = Client(enforce_csrf_checks=True)
    token = csrf_token(client)
    response = client.post(
        "/api/v1/auth/login",
        data={"email": "auth@mova.local", "password": "correct-password"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "auth@mova.local"
    assert AuditEvent.objects.filter(
        tenant=auth_fixture["tenant"], action="auth.login", actor=auth_fixture["user"]
    ).exists()

    session = client.get("/api/v1/auth/session")
    assert session.status_code == 200
    assert session.json()["authenticated"] is True

    context = client.get("/api/v1/context")
    assert context.status_code == 200
    payload = context.json()
    assert payload["active_tenant"]["id"] == str(auth_fixture["tenant"].id)
    assert payload["active_organization"]["id"] == str(auth_fixture["organization"].id)
    assert "organization.site.create" in payload["permissions"]

    logout_token = response.json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/logout",
        content_type="application/json",
        HTTP_X_CSRFTOKEN=logout_token,
    )
    assert response.status_code == 204
    assert client.get("/api/v1/context").status_code == 403


def test_invalid_login_is_rejected_without_user_enumeration(client, auth_fixture):
    token = csrf_token(client)

    response = client.post(
        "/api/v1/auth/login",
        data={"email": "auth@mova.local", "password": "wrong-password"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    assert response.status_code == 403
    assert response.json()["error"]["message"] == "Invalid email or password."


def test_context_requires_authentication(client):
    response = client.get("/api/v1/context")

    assert response.status_code == 403
