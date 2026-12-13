"""Slice C: organization profile API, permissions, isolation, audit/outbox."""
from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant

PROFILE_URL = "/api/v1/organization/profile"


@pytest.fixture()
def profile_data(db):
    tenant = Tenant.objects.create(name="Profile Tenant", slug="profile-tenant")
    tenant_b = Tenant.objects.create(name="Other Tenant", slug="profile-other-tenant")
    organization = Organization.objects.create(
        tenant=tenant, name="Profile Org", code="PROF"
    )
    organization_b = Organization.objects.create(
        tenant=tenant, name="Sibling Org", code="SIB"
    )
    organization_other_tenant = Organization.objects.create(
        tenant=tenant_b, name="Foreign Org", code="FOREIGN"
    )

    def make_user(email, role):
        user = User.objects.create_user(email=email, password="test-pass")
        membership = TenantMembership.objects.create(
            tenant=tenant, user=user, role=role
        )
        org_membership = OrganizationMembership.objects.create(
            tenant=tenant, organization=organization, user=user, role=role
        )
        return user, membership, org_membership

    owner, owner_membership, _owner_org_membership = make_user("p-owner@mova.local", "owner")
    member, member_membership, member_org_membership = make_user(
        "p-member@mova.local", "member"
    )
    roles = ensure_system_roles(tenant)
    for membership, role_code in (
        (owner_membership, "owner"),
        (member_membership, "member"),
    ):
        ensure_assignment(tenant, membership, roles[role_code], scope_type="tenant")
        ensure_assignment(
            tenant,
            membership,
            roles[role_code],
            scope_type="organization",
            organization=organization,
        )

    # Outsider: member of the sibling organization and of the other tenant only.
    outsider = User.objects.create_user(email="outsider@mova.local", password="test-pass")
    outsider_tenant_b_membership = TenantMembership.objects.create(
        tenant=tenant_b, user=outsider, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant_b, organization=organization_other_tenant, user=outsider, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=tenant, organization=organization_b, user=outsider, role="member"
    )
    roles_b = ensure_system_roles(tenant_b)
    ensure_assignment(
        tenant_b, outsider_tenant_b_membership, roles_b["owner"], scope_type="tenant"
    )
    ensure_assignment(
        tenant_b,
        outsider_tenant_b_membership,
        roles_b["owner"],
        scope_type="organization",
        organization=organization_other_tenant,
    )

    return {
        "tenant": tenant,
        "organization": organization,
        "organization_b": organization_b,
        "organization_other_tenant": organization_other_tenant,
        "owner": owner,
        "member": member,
        "member_org_membership": member_org_membership,
        "outsider": outsider,
        "tenant_b": tenant_b,
    }


def org_headers(data):
    return {"HTTP_X_ORGANIZATION_ID": str(data["organization"].id)}


@pytest.mark.django_db
def test_owner_can_get_profile_with_optional_defaults(client, profile_data):
    client.force_login(profile_data["owner"])
    response = client.get(PROFILE_URL, **org_headers(profile_data))
    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == str(profile_data["organization"].id)
    assert payload["name"] == "Profile Org"
    assert payload["code"] == "PROF"
    assert payload["status"] == "active"
    for field in (
        "organization_type",
        "email",
        "phone",
        "country",
        "timezone",
        "base_currency",
        "fiscal_year_start_month",
        "locale",
    ):
        assert payload[field] is None
    assert "tenant" not in payload and "tenant_id" not in payload


@pytest.mark.django_db
def test_owner_can_patch_profile_with_audit_and_outbox(client, profile_data):
    client.force_login(profile_data["owner"])
    response = client.patch(
        PROFILE_URL,
        data={
            "name": "Profile Org Renamed",
            "organization_type": "company",
            "email": "hello@example.org",
            "phone": "+265 1 234 567",
            "country": "MW",
            "timezone": "Africa/Blantyre",
            "base_currency": "MWK",
            "fiscal_year_start_month": 7,
            "locale": "en",
        },
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 200, response.content
    payload = response.json()
    assert payload["name"] == "Profile Org Renamed"
    assert payload["organization_type"] == "company"
    assert payload["base_currency"] == "MWK"

    profile_data["organization"].refresh_from_db()
    assert profile_data["organization"].email == "hello@example.org"

    audit = AuditEvent.objects.get(
        tenant=profile_data["tenant"], action="organization.profile.updated"
    )
    assert audit.actor == profile_data["owner"]
    assert str(audit.target_id) == str(profile_data["organization"].id)
    assert audit.before == {
        "name": "Profile Org",
        "organization_type": None,
        "email": None,
        "phone": None,
        "country": None,
        "timezone": None,
        "base_currency": None,
        "fiscal_year_start_month": None,
        "locale": None,
    }
    assert audit.after["email"] == "hello@example.org"
    assert audit.after["fiscal_year_start_month"] == 7

    event = OutboxEvent.objects.get(
        tenant=profile_data["tenant"], event_type="organization.profile.updated"
    )
    assert event.payload["organization_id"] == str(profile_data["organization"].id)
    assert "email" in event.payload["changed_fields"]


@pytest.mark.django_db
def test_partial_update_and_clearing_field(client, profile_data):
    organization = profile_data["organization"]
    organization.email = "old@example.org"
    organization.city = "Blantyre"
    organization.save()
    client.force_login(profile_data["owner"])
    response = client.patch(
        PROFILE_URL,
        data={"city": ""},
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 200
    assert response.json()["city"] is None
    assert response.json()["email"] == "old@example.org"
    audit = AuditEvent.objects.get(
        tenant=profile_data["tenant"], action="organization.profile.updated"
    )
    assert audit.before == {"city": "Blantyre"}
    assert audit.after == {"city": None}


@pytest.mark.django_db
def test_clearing_validated_fields_with_empty_string(client, profile_data):
    organization = profile_data["organization"]
    organization.country = "MW"
    organization.timezone = "Africa/Blantyre"
    organization.base_currency = "MWK"
    organization.locale = "en"
    organization.fiscal_year_start_month = 7
    organization.phone = "+265 111 222"
    organization.save()
    client.force_login(profile_data["owner"])
    response = client.patch(
        PROFILE_URL,
        data={
            "country": "",
            "timezone": "",
            "base_currency": "",
            "locale": "",
            "fiscal_year_start_month": None,
            "phone": "",
            "email": "",
        },
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 200, response.content
    payload = response.json()
    assert payload["country"] is None
    assert payload["timezone"] is None
    assert payload["base_currency"] is None
    assert payload["locale"] is None
    assert payload["fiscal_year_start_month"] is None
    assert payload["phone"] is None


@pytest.mark.django_db
def test_unchanged_patch_creates_no_audit_or_event(client, profile_data):
    client.force_login(profile_data["owner"])
    response = client.patch(
        PROFILE_URL,
        data={"name": "Profile Org"},
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 200
    assert not AuditEvent.objects.filter(
        tenant=profile_data["tenant"], action="organization.profile.updated"
    ).exists()
    assert not OutboxEvent.objects.filter(
        tenant=profile_data["tenant"], event_type="organization.profile.updated"
    ).exists()


@pytest.mark.django_db
def test_member_can_read_but_cannot_update(client, profile_data):
    client.force_login(profile_data["member"])
    headers = org_headers(profile_data)
    assert client.get(PROFILE_URL, **headers).status_code == 200
    response = client.patch(
        PROFILE_URL,
        data={"email": "sneaky@example.org"},
        content_type="application/json",
        **headers,
    )
    assert response.status_code == 403
    profile_data["organization"].refresh_from_db()
    assert profile_data["organization"].email is None


@pytest.mark.django_db
def test_user_without_read_permission_is_denied(client, profile_data):
    user = User.objects.create_user(email="no-perm@mova.local", password="test-pass")
    TenantMembership.objects.create(
        tenant=profile_data["tenant"], user=user, role="member"
    )
    OrganizationMembership.objects.create(
        tenant=profile_data["tenant"],
        organization=profile_data["organization"],
        user=user,
        role="member",
    )
    client.force_login(user)
    assert client.get(PROFILE_URL, **org_headers(profile_data)).status_code == 403


@pytest.mark.django_db
def test_inactive_organization_membership_is_denied(client, profile_data):
    profile_data["member_org_membership"].is_active = False
    profile_data["member_org_membership"].save()
    client.force_login(profile_data["member"])
    assert client.get(PROFILE_URL, **org_headers(profile_data)).status_code == 403


@pytest.mark.django_db
def test_missing_organization_context_is_denied(client, profile_data):
    user = User.objects.create_user(email="no-org@mova.local", password="test-pass")
    TenantMembership.objects.create(
        tenant=profile_data["tenant"], user=user, role="owner"
    )
    client.force_login(user)
    assert client.get(PROFILE_URL).status_code == 403


@pytest.mark.django_db
def test_cross_organization_and_cross_tenant_access_is_denied(client, profile_data):
    client.force_login(profile_data["outsider"])
    # Sibling organization in tenant A: the outsider is only a member there
    # with no assignment, and selecting Profile Org is not a membership.
    response = client.get(PROFILE_URL, **org_headers(profile_data))
    assert response.status_code == 403
    assert b"Profile Org" not in response.content

    # Cross-tenant selector to tenant B's organization while context is A.
    response = client.get(
        PROFILE_URL,
        HTTP_X_TENANT_ID=str(profile_data["tenant"].id),
        HTTP_X_ORGANIZATION_ID=str(profile_data["organization_other_tenant"].id),
    )
    assert response.status_code == 403


@pytest.mark.django_db
def test_tampered_identifiers_in_body_are_ineffective(client, profile_data):
    client.force_login(profile_data["owner"])
    data = profile_data["tenant"]
    response = client.patch(
        PROFILE_URL,
        data={
            "id": str(profile_data["organization_b"].id),
            "tenant": str(data.id),
            "tenant_id": str(data.id),
            "organization_id": str(profile_data["organization_b"].id),
            "code": "HACKED",
            "status": "archived",
            "created_at": "2000-01-01T00:00:00Z",
            "city": "Lilongwe",
        },
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 200, response.content
    organization = profile_data["organization"]
    organization.refresh_from_db()
    assert organization.code == "PROF"
    assert organization.status == "active"
    assert organization.tenant_id == data.id
    assert organization.city == "Lilongwe"
    profile_data["organization_b"].refresh_from_db()
    assert profile_data["organization_b"].city is None


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email"},
        {"country": "MWI"},
        {"country": "mw"},
        {"country": "M1"},
        {"base_currency": "MWKX"},
        {"base_currency": "mwk"},
        {"timezone": "Not/AZone"},
        {"fiscal_year_start_month": 13},
        {"fiscal_year_start_month": 0},
        {"organization_type": "malawi_specific_free_text"},
        {"locale": "not a locale!!"},
        {"phone": "call-me-maybe"},
        {"registration_number": "x" * 65},
    ],
)
@pytest.mark.django_db
def test_invalid_profile_values_are_rejected(client, profile_data, payload):
    client.force_login(profile_data["owner"])
    response = client.patch(
        PROFILE_URL,
        data=payload,
        content_type="application/json",
        **org_headers(profile_data),
    )
    assert response.status_code == 400, response.content
    assert "error" in response.json()
    assert not AuditEvent.objects.filter(
        tenant=profile_data["tenant"], action="organization.profile.updated"
    ).exists()
    assert not OutboxEvent.objects.filter(
        tenant=profile_data["tenant"], event_type="organization.profile.updated"
    ).exists()


@pytest.mark.django_db
def test_outbox_failure_rolls_back_profile_and_audit(client, profile_data, monkeypatch):
    def failing_enqueue(**_kwargs):
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(
        "platform_core.api.organization_profile.enqueue_event", failing_enqueue
    )
    client.force_login(profile_data["owner"])
    with pytest.raises(RuntimeError):
        client.patch(
            PROFILE_URL,
            data={"email": "rollback@example.org"},
            content_type="application/json",
            **org_headers(profile_data),
        )
    profile_data["organization"].refresh_from_db()
    assert profile_data["organization"].email is None
    assert not AuditEvent.objects.filter(
        tenant=profile_data["tenant"], action="organization.profile.updated"
    ).exists()


@pytest.mark.django_db
def test_model_validation_rejects_bad_fiscal_month_and_timezone(db):
    tenant = Tenant.objects.create(name="Model Tenant", slug="model-tenant")
    organization = Organization(
        tenant=tenant,
        name="Bad",
        code="BAD",
        fiscal_year_start_month=13,
        timezone="Mars/Olympus",
    )
    with pytest.raises(ValidationError):
        organization.full_clean()


@pytest.mark.django_db
def test_anonymous_is_denied(client):
    assert client.get(PROFILE_URL).status_code in {401, 403}
