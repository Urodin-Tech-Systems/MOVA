"""Slice A: Django-side proof for the Next.js same-origin proxy design.

The browser talks only to the Next.js web origin, which proxies /api/v1/*.
Django therefore sees a browser Origin naming the web origin while the
upstream Host is the API. Unsafe requests are accepted only when that
origin is in CSRF_TRUSTED_ORIGINS; the CSRF token check applies regardless.
End-to-end proof through the running Next.js proxy is covered by the
documented smoke procedure in docs/operations/COMMANDS.md.
"""
from __future__ import annotations

import pytest
from django.test import Client, override_settings

from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def origin_fixture(db):
    tenant = Tenant.objects.create(name="Origin Tenant", slug="origin-tenant")
    organization = Organization.objects.create(
        tenant=tenant, name="Origin Organization", code="ORIGIN"
    )
    user = User.objects.create_user(
        email="origin@mova.local", password="correct-password", full_name="Origin User"
    )
    membership = TenantMembership.objects.create(tenant=tenant, user=user, role="owner")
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
    return {"tenant": tenant, "organization": organization, "user": user}


def _csrf_token(client) -> str:
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 200
    return response.json()["csrf_token"]


@pytest.mark.parametrize(
    "trusted_origins,expected_status",
    [
        (["http://127.0.0.1:3000"], 200),
        ([], 403),
    ],
)
def test_login_origin_trust_follows_csrf_trusted_origins(
    origin_fixture, trusted_origins, expected_status
):
    client = Client(enforce_csrf_checks=True)
    with override_settings(CSRF_TRUSTED_ORIGINS=trusted_origins):
        token = _csrf_token(client)
        response = client.post(
            "/api/v1/auth/login",
            data={"email": "origin@mova.local", "password": "correct-password"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="http://127.0.0.1:3000",
        )
    assert response.status_code == expected_status


def test_trusted_origin_still_requires_csrf_token(origin_fixture):
    client = Client(enforce_csrf_checks=True)
    with override_settings(CSRF_TRUSTED_ORIGINS=["http://127.0.0.1:3000"]):
        response = client.post(
            "/api/v1/auth/login",
            data={"email": "origin@mova.local", "password": "correct-password"},
            content_type="application/json",
            HTTP_ORIGIN="http://127.0.0.1:3000",
        )
    assert response.status_code == 403
