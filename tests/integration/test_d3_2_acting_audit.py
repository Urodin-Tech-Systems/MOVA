"""Increment 1.2-D3.2: delegated acting-as audit attribution.

Policy (services.evaluate_authorization): a delegation is attributed only
when *every* authorizing grant came through legacy delegation; any direct
grant sufficient on its own (incl. mixed) records the action as direct.
PostgreSQL RLS/append-only evidence lives in
tests/security/test_d3_2_audit_rls.py; SQLite here proves application logic.
"""

from __future__ import annotations

import pytest
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.audit.service import record_audit_event
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.authorization.models import Delegation, RoleAssignment
from platform_core.authorization.services import evaluate_authorization
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def d32(db):
    tenant = Tenant.objects.create(name="D32 Tenant", slug="d32-tenant")
    org = Organization.objects.create(tenant=tenant, name="D32 Org", code="D32ORG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        om = OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm, om

    owner, owner_tm, _ = make_user("d32-owner@mova.local")
    bare, bare_tm, bare_om = make_user("d32-bare@mova.local")
    roles = ensure_system_roles(tenant)
    owner_assignment = ensure_assignment(tenant, owner_tm, roles["owner"], scope_type="tenant")
    return {
        "tenant": tenant,
        "org": org,
        "owner": owner,
        "owner_tm": owner_tm,
        "owner_assignment": owner_assignment,
        "bare": bare,
        "bare_tm": bare_tm,
        "bare_om": bare_om,
        "roles": roles,
    }


def make_delegation(data, **overrides):
    kwargs = {
        "tenant": data["tenant"],
        "from_assignment": data["owner_assignment"],
        "to_membership": data["bare_tm"],
        "created_by": data["owner"],
    }
    kwargs.update(overrides)
    return Delegation.objects.create(**kwargs)


def post_site(client, data, user, code, **extra):
    client.force_login(user)
    payload = {"name": code, "code": code}
    payload.update(extra)
    return client.post(
        "/api/v1/sites",
        data=payload,
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(data["org"].id),
    )


def site_audits(tenant, actor):
    return (
        AuditEvent.objects.filter(
            tenant=tenant, actor=actor, action="organization.site.create"
        )
        .order_by("created_at")
    )


def test_direct_action_records_null_acting_fields(d32, client):
    response = post_site(client, d32, d32["owner"], "D32DIR")
    assert response.status_code == 201, response.content
    event = site_audits(d32["tenant"], d32["owner"]).latest("created_at")
    assert event.acting_for_id is None
    assert event.delegation_id is None


def test_delegated_only_action_records_actual_and_represented_users(d32, client):
    delegation = make_delegation(d32)
    # Tamper attempt: client-supplied identity fields must be ignored.
    response = post_site(
        client,
        d32,
        d32["bare"],
        "D32DEL",
        acting_for_user_id=str(d32["bare"].id),
        delegation_id="00000000-0000-0000-0000-000000000000",
        actor_id=str(d32["owner"].id),
    )
    assert response.status_code == 201, response.content
    event = site_audits(d32["tenant"], d32["bare"]).latest("created_at")
    assert event.actor_id == d32["bare"].id
    assert event.acting_for_id == d32["owner"].id
    assert event.delegation_id == delegation.id
    # No leak to the next request on the same thread: owner acts direct.
    response = post_site(client, d32, d32["owner"], "D32AFT")
    assert response.status_code == 201, response.content
    after = site_audits(d32["tenant"], d32["owner"]).latest("created_at")
    assert after.acting_for_id is None and after.delegation_id is None


def test_mixed_direct_and_delegated_records_direct(d32, client):
    make_delegation(d32)
    ensure_assignment(d32["tenant"], d32["bare_tm"], d32["roles"]["owner"], scope_type="tenant")
    response = post_site(client, d32, d32["bare"], "D32MIX")
    assert response.status_code == 201, response.content
    event = site_audits(d32["tenant"], d32["bare"]).latest("created_at")
    assert event.acting_for_id is None
    assert event.delegation_id is None


def test_evaluator_attribution_fields(d32):
    delegation = make_delegation(d32)
    decision = evaluate_authorization(
        user=d32["bare"],
        permission_code="organization.site.create",
        tenant=d32["tenant"],
        organization=d32["org"],
        membership=d32["bare_tm"],
        organization_membership=d32["bare_om"],
    )
    assert decision.allowed and decision.source_kind == "legacy_delegation"
    assert decision.delegation_id == str(delegation.id)
    assert decision.acting_for_user_id == str(d32["owner"].id)


def test_revoked_delegation_denied_and_not_attributed(d32, client):
    make_delegation(d32, status=Delegation.Status.REVOKED)
    response = post_site(client, d32, d32["bare"], "D32REV")
    assert response.status_code == 403
    assert not site_audits(d32["tenant"], d32["bare"]).exists()


def test_expired_delegation_denied_and_not_attributed(d32, client):
    past = timezone.now() - timezone.timedelta(hours=1)
    make_delegation(d32, effective_from=past - timezone.timedelta(days=1), effective_to=past)
    response = post_site(client, d32, d32["bare"], "D32EXP")
    assert response.status_code == 403
    assert not site_audits(d32["tenant"], d32["bare"]).exists()


def test_service_validation_rejects_bad_attribution(d32):
    delegation = make_delegation(d32)
    other_tenant = Tenant.objects.create(name="D32 Other", slug="d32-other")
    cross = Delegation.objects.create(
        tenant=other_tenant,
        from_assignment=d32["owner_assignment"],
        to_membership=d32["bare_tm"],
        created_by=d32["owner"],
    )
    with pytest.raises(ValueError):
        record_audit_event(
            tenant=d32["tenant"], actor=d32["bare"], action="x.y", delegation_id=cross.id
        )
    with pytest.raises(ValueError):
        record_audit_event(
            tenant=d32["tenant"],
            actor=d32["bare"],
            action="x.y",
            delegation_id=delegation.id,
            acting_for_user_id=d32["bare"].id,
        )
    with pytest.raises(ValueError):
        record_audit_event(
            tenant=d32["tenant"],
            actor=d32["bare"],
            action="x.y",
            acting_for_user_id=d32["owner"].id,
        )
    revoked = make_delegation(d32, status=Delegation.Status.REVOKED)
    with pytest.raises(ValueError):
        record_audit_event(
            tenant=d32["tenant"], actor=d32["bare"], action="x.y", delegation_id=revoked.id
        )
    # Delegation-only reference derives acting_for from the delegation.
    event = record_audit_event(
        tenant=d32["tenant"], actor=d32["bare"], action="x.z", delegation_id=delegation.id
    )
    assert event.acting_for_id == d32["owner"].id
    assert event.delegation_id == delegation.id
    # Outbox/atomicity companions are covered by governance tests; here the
    # pair constraint is exercised through the ORM check path.
    assert RoleAssignment.objects.filter(tenant=d32["tenant"]).exists()
