"""Increment 1.2-D3.5: DelegationGrant lifecycle APIs.

SQLite proves application logic; PostgreSQL concurrency/RLS evidence
for D3.5 lives in tests/security/test_d3_5_concurrency.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.authorization.models import (
    DelegationGrant,
    DelegationGrantPermission,
    GovernanceChange,
    Permission,
    RoleAssignment,
)
from platform_core.authorization.services import evaluate_authorization
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant

BASE = "/api/v1/delegation-grants"
GOV = "/api/v1/authorization/governance-changes"


@pytest.fixture()
def d35(db):
    tenant = Tenant.objects.create(name="D35 Tenant", slug="d35-tenant")
    org = Organization.objects.create(tenant=tenant, name="D35 Org", code="D35ORG")
    other_tenant = Tenant.objects.create(name="D35 Other", slug="d35-other")

    def make_user(email, tenant=tenant, org_membership=True):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        om = None
        if org_membership and tenant is not None:
            om = OrganizationMembership.objects.create(
                tenant=tenant, organization=org, user=user, role="member"
            )
        return user, tm, om

    delegator, delegator_tm, delegator_om = make_user("d35-delegator@mova.local")
    recipient, recipient_tm, recipient_om = make_user("d35-recipient@mova.local")
    checker, checker_tm, checker_om = make_user("d35-checker@mova.local")
    checker2, checker2_tm, checker2_om = make_user("d35-checker2@mova.local")
    outsider, outsider_tm, outsider_om = make_user("d35-outsider@mova.local")
    other_user, other_tm, _ = make_user(
        "d35-other-tenant@mova.local", tenant=other_tenant, org_membership=False
    )
    roles = ensure_system_roles(tenant)
    source_tenant = ensure_assignment(tenant, delegator_tm, roles["owner"], scope_type="tenant")
    source_org = ensure_assignment(
        tenant, delegator_tm, roles["owner"], scope_type="organization", organization=org
    )
    member_source = ensure_assignment(
        tenant, delegator_tm, roles["member"], scope_type="tenant"
    )
    for tm in (checker_tm, checker2_tm):
        ensure_assignment(tenant, tm, roles["owner"], scope_type="tenant")
    return {
        "tenant": tenant, "org": org, "other_tenant": other_tenant,
        "delegator": delegator, "delegator_tm": delegator_tm, "delegator_om": delegator_om,
        "recipient": recipient, "recipient_tm": recipient_tm, "recipient_om": recipient_om,
        "checker": checker, "checker_tm": checker_tm,
        "checker2": checker2, "checker2_tm": checker2_tm,
        "outsider": outsider, "outsider_tm": outsider_tm, "outsider_om": outsider_om,
        "other_user": other_user, "other_tm": other_tm,
        "roles": roles, "source_tenant": source_tenant, "source_org": source_org,
        "member_source": member_source,
    }


def create_body(data, **overrides):
    now = timezone.now()
    body = {
        "recipient_membership_id": str(data["recipient_tm"].id),
        "source_assignment_id": str(data["source_tenant"].id),
        "scope_type": "organization",
        "organization_id": str(data["org"].id),
        "permission_codes": ["organization.site.read"],
        "reason": "Cover absence",
        "effective_from": now.isoformat(),
        "expires_at": (now + timedelta(days=30)).isoformat(),
    }
    body.update(overrides)
    return body


def post(client, user, path, body=None, org=None, tenant_id=None):
    client.force_login(user)
    headers = {}
    if org is not None:
        headers["HTTP_X_ORGANIZATION_ID"] = str(org.id)
    if tenant_id is not None:
        headers["HTTP_X_TENANT_ID"] = str(tenant_id)
    return client.post(path, data=body or {}, content_type="application/json", **headers)


def get(client, user, path, org=None, tenant_id=None):
    client.force_login(user)
    headers = {}
    if org is not None:
        headers["HTTP_X_ORGANIZATION_ID"] = str(org.id)
    if tenant_id is not None:
        headers["HTTP_X_TENANT_ID"] = str(tenant_id)
    return client.get(path, **headers)


def create_standard(data, client, **overrides):
    return post(client, data["delegator"], BASE, create_body(data, **overrides), org=data["org"])


def evaluate_recipient(data, code="organization.site.read"):
    return evaluate_authorization(
        user=data["recipient"], permission_code=code, tenant=data["tenant"],
        organization=data["org"], membership=data["recipient_tm"],
        organization_membership=data["recipient_om"],
    )


def grant_row(data, grant_id):
    return DelegationGrant.objects.get(id=grant_id, tenant=data["tenant"])


# --- creation ---------------------------------------------------------------


def test_standard_create_pending_awaiting_acceptance(d35, client):
    response = create_standard(d35, client)
    assert response.status_code == 201, response.content
    payload = response.json()
    assert payload["status"] == "pending"
    assert payload["lifecycle_state"] == "awaiting_acceptance"
    assert payload["accepted_at"] is None and payload["accepted_by_id"] is None
    assert payload["governance_change_id"] is None
    assert payload["has_sensitive_permissions"] is False
    assert payload["version"] == 1
    assert evaluate_recipient(d35).allowed is False


def test_sensitive_create_202_awaiting_both(d35, client):
    response = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    )
    assert response.status_code == 202, response.content
    payload = response.json()
    assert payload["status"] == "pending"
    assert payload["lifecycle_state"] == "awaiting_both"
    assert payload["has_sensitive_permissions"] is True
    assert payload["sensitive_permission_codes"] == ["organization.site.create"]
    assert payload["governance_change_id"]
    change = GovernanceChange.objects.get(id=payload["governance_change_id"])
    assert change.change_type == GovernanceChange.ChangeType.DELEGATION_GRANT
    assert change.status == GovernanceChange.Status.PENDING
    assert str(change.maker_id) == str(d35["delegator"].id)
    assert change.expected_version == 1


def test_create_rejects_subset_beyond_source_role(d35, client):
    response = post(
        client, d35["delegator"], BASE,
        create_body(
            d35,
            source_assignment_id=str(d35["member_source"].id),
            permission_codes=["organization.site.create"],
        ),
        org=d35["org"],
    )
    assert response.status_code == 400, response.content
    assert DelegationGrant.objects.filter(tenant=d35["tenant"]).count() == 0


@pytest.mark.parametrize("codes", [["platform.support.access"], ["nope.unknown"], []])
def test_create_rejects_unknown_platform_empty_subsets(d35, client, codes):
    response = create_standard(d35, client, permission_codes=codes)
    assert response.status_code == 400, response.content
    assert DelegationGrant.objects.filter(tenant=d35["tenant"]).count() == 0


def test_create_rejects_self_delegation_and_inactive_recipient(d35, client):
    response = create_standard(d35, client, recipient_membership_id=str(d35["delegator_tm"].id))
    assert response.status_code == 400
    TenantMembership.objects.filter(id=d35["recipient_tm"].id).update(is_active=False)
    response = create_standard(d35, client)
    assert response.status_code == 400
    assert "invalid_recipient" in response.json()["error"]["code"]


def test_create_rejects_broader_scope_than_source(d35, client):
    response = post(
        client, d35["delegator"], BASE,
        create_body(
            d35,
            source_assignment_id=str(d35["source_org"].id),
            scope_type="tenant",
            organization_id=None,
        ),
        org=d35["org"],
    )
    assert response.status_code == 400, response.content


def test_create_rejects_expiry_window_violations(d35, client):
    now = timezone.now()
    response = create_standard(
        d35, client,
        effective_from=now.isoformat(),
        expires_at=(now - timedelta(days=1)).isoformat(),
    )
    assert response.status_code == 400
    response = create_standard(
        d35, client,
        effective_from=now.isoformat(),
        expires_at=(now + timedelta(days=91)).isoformat(),
    )
    assert response.status_code == 400, response.content


def test_create_ignores_client_supplied_protected_fields(d35, client):
    body = create_body(
        d35,
        status="active",
        accepted_by_id=str(d35["recipient"].id),
        accepted_at=timezone.now().isoformat(),
        tenant_id=str(d35["other_tenant"].id),
        governance_approved_at=timezone.now().isoformat(),
        version=99,
    )
    response = post(client, d35["delegator"], BASE, body, org=d35["org"])
    assert response.status_code == 201, response.content
    payload = response.json()
    assert payload["status"] == "pending"
    assert payload["accepted_at"] is None
    assert payload["version"] == 1


def test_create_duplicate_conflict(d35, client):
    assert create_standard(d35, client).status_code == 201
    response = create_standard(d35, client)
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "duplicate_grant"


def test_create_cross_tenant_recipient_rejected(d35, client):
    response = create_standard(d35, client, recipient_membership_id=str(d35["other_tm"].id))
    assert response.status_code == 400


# --- acceptance / activation --------------------------------------------------


def test_recipient_accept_activates_standard_grant(d35, client):
    grant_id = create_standard(d35, client).json()["id"]
    response = post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert response.status_code == 200, response.content
    payload = response.json()
    assert payload["status"] == "active"
    assert payload["accepted_by_id"] == str(d35["recipient"].id)
    assert evaluate_recipient(d35).allowed is True
    # repeat acceptance is idempotent: no version churn
    again = post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert again.status_code == 200
    assert again.json()["version"] == payload["version"]


def test_accept_by_unrelated_and_delegator_denied(d35, client):
    grant_id = create_standard(d35, client).json()["id"]
    outsider = post(client, d35["outsider"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert outsider.status_code == 404, outsider.content
    delegator = post(client, d35["delegator"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert delegator.status_code == 403, delegator.content
    assert grant_row(d35, grant_id).status == "pending"


def test_sensitive_accept_alone_waits_for_governance(d35, client):
    grant_id = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()["id"]
    accepted = post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["status"] == "pending"
    assert accepted.json()["lifecycle_state"] == "awaiting_governance"
    assert evaluate_recipient(d35, "organization.site.create").allowed is False


def test_sensitive_approve_then_accept_activates(d35, client):
    created = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()
    approved = post(
        client, d35["checker"],
        f"{GOV}/{created['governance_change_id']}/approve", org=d35["org"],
    )
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "applied"
    grant = grant_row(d35, created["id"])
    assert grant.status == "pending"  # approved but unaccepted: never active
    assert grant.governance_approved_at is not None
    detail = get(client, d35["checker"], f"{BASE}/{created['id']}", org=d35["org"]).json()
    assert detail["lifecycle_state"] == "awaiting_acceptance"
    assert evaluate_recipient(d35, "organization.site.create").allowed is False
    accepted = post(client, d35["recipient"], f"{BASE}/{created['id']}/accept", org=d35["org"])
    assert accepted.json()["status"] == "active"
    assert evaluate_recipient(d35, "organization.site.create").allowed is True


def test_sensitive_accept_then_approve_activates(d35, client):
    created = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()
    accepted = post(client, d35["recipient"], f"{BASE}/{created['id']}/accept", org=d35["org"])
    assert accepted.json()["status"] == "pending"
    approved = post(
        client, d35["checker"],
        f"{GOV}/{created['governance_change_id']}/approve", org=d35["org"],
    )
    assert approved.status_code == 200, approved.content
    grant = grant_row(d35, created["id"])
    assert grant.status == "active"
    assert evaluate_recipient(d35, "organization.site.create").allowed is True


def test_maker_cannot_approve_or_reject_own_grant(d35, client):
    created = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()
    for verb in ("approve", "reject"):
        response = post(
            client, d35["delegator"],
            f"{GOV}/{created['governance_change_id']}/{verb}", org=d35["org"],
        )
        assert response.status_code == 403, (verb, response.content)


def test_delegated_manage_cannot_check_or_create(d35, client):
    # Give the outsider authorization.delegation.manage ONLY through an
    # active new DelegationGrant from the delegator's owner assignment.
    now = timezone.now()
    grant = DelegationGrant.objects.create(
        tenant=d35["tenant"], organization=d35["org"],
        delegator=d35["delegator"], delegator_membership=d35["delegator_tm"],
        recipient=d35["outsider"], recipient_membership=d35["outsider_tm"],
        source_assignment=d35["source_tenant"], scope=d35["source_tenant"].scope,
        status=DelegationGrant.Status.ACTIVE, acceptance_required=True,
        accepted_by=d35["outsider"], accepted_at=now,
        effective_from=now - timedelta(hours=1), expires_at=now + timedelta(days=30),
        reason="Cover", created_by=d35["delegator"],
    )
    DelegationGrantPermission.objects.create(
        tenant=d35["tenant"], grant=grant,
        permission=Permission.objects.get(code="authorization.delegation.manage"),
    )
    # the delegated grant really does confer ordinary (non-direct) authority
    delegated = evaluate_authorization(
        user=d35["outsider"], permission_code="authorization.delegation.manage",
        tenant=d35["tenant"], organization=d35["org"],
        membership=d35["outsider_tm"], organization_membership=d35["outsider_om"],
    )
    assert delegated.allowed and delegated.source_kind == "delegation_grant"
    # ...but never direct-only management or checker authority.
    created = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()
    approve = post(
        client, d35["outsider"],
        f"{GOV}/{created['governance_change_id']}/approve", org=d35["org"],
    )
    assert approve.status_code == 403, approve.content
    create_resp = post(
        client, d35["outsider"], BASE,
        create_body(d35, recipient_membership_id=str(d35["recipient_tm"].id)),
        org=d35["org"],
    )
    assert create_resp.status_code == 403, create_resp.content


def test_rejection_and_cancellation_leave_grant_non_active(d35, client):
    created = create_standard(
        d35, client, permission_codes=["organization.site.create"]
    ).json()
    rejected = post(
        client, d35["checker"],
        f"{GOV}/{created['governance_change_id']}/reject", org=d35["org"],
    )
    assert rejected.status_code == 200
    detail = get(client, d35["checker"], f"{BASE}/{created['id']}", org=d35["org"]).json()
    assert detail["status"] == "pending"
    assert detail["lifecycle_state"] == "governance_rejected"
    accepted = post(client, d35["recipient"], f"{BASE}/{created['id']}/accept", org=d35["org"])
    assert accepted.json()["status"] == "pending"

    created2 = create_standard(
        d35, client, permission_codes=["organization.site.create"],
        recipient_membership_id=str(d35["outsider_tm"].id),
    ).json()
    cancelled = post(
        client, d35["delegator"],
        f"{GOV}/{created2['governance_change_id']}/cancel", org=d35["org"],
    )
    assert cancelled.status_code == 200, cancelled.content
    detail2 = get(client, d35["checker"], f"{BASE}/{created2['id']}", org=d35["org"]).json()
    assert detail2["lifecycle_state"] == "governance_cancelled"


def test_accept_does_not_activate_when_source_assignment_suspended(d35, client):
    grant_id = create_standard(d35, client).json()["id"]
    RoleAssignment.objects.filter(id=d35["source_tenant"].id).update(
        status=RoleAssignment.Status.SUSPENDED
    )
    accepted = post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["status"] == "pending"  # acceptance recorded, source dead
    assert evaluate_recipient(d35).allowed is False


def test_accept_after_expiry_marks_expired(d35, client):
    now = timezone.now()
    grant_id = create_standard(
        d35, client,
        effective_from=(now - timedelta(days=2)).isoformat(),
        expires_at=(now + timedelta(days=30)).isoformat(),
    ).json()["id"]
    DelegationGrant.objects.filter(id=grant_id).update(
        expires_at=now - timedelta(days=1)
    )
    response = post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    assert response.status_code == 409, response.content
    assert grant_row(d35, grant_id).status == "expired"
    assert AuditEvent.objects.filter(
        tenant=d35["tenant"], action="authorization.delegation_grant.expired"
    ).exists()


# --- suspend / reactivate / revoke / withdraw ---------------------------------


def _active_standard_grant(data, client):
    grant_id = create_standard(data, client).json()["id"]
    post(client, data["recipient"], f"{BASE}/{grant_id}/accept", org=data["org"])
    return grant_id


def test_suspend_reactivate_revoke_lifecycle(d35, client):
    grant_id = _active_standard_grant(d35, client)
    assert evaluate_recipient(d35).allowed is True
    suspended = post(
        client, d35["delegator"], f"{BASE}/{grant_id}/suspend",
        {"reason": "Investigation"}, org=d35["org"],
    )
    assert suspended.status_code == 200, suspended.content
    assert suspended.json()["status"] == "suspended"
    assert suspended.json()["suspended_by_id"] == str(d35["delegator"].id)
    assert evaluate_recipient(d35).allowed is False  # immediate
    # cannot accept a suspended grant into life
    reactivate_pending = post(
        client, d35["delegator"], f"{BASE}/{grant_id}/reactivate", org=d35["org"]
    )
    assert reactivate_pending.status_code == 200, reactivate_pending.content
    assert evaluate_recipient(d35).allowed is True
    revoked = post(
        client, d35["checker"], f"{BASE}/{grant_id}/revoke",
        {"reason": "No longer needed"}, org=d35["org"],
    )
    assert revoked.json()["status"] == "revoked"
    assert evaluate_recipient(d35).allowed is False
    for path, body in (
        (f"{BASE}/{grant_id}/reactivate", {}),
        (f"{BASE}/{grant_id}/suspend", {"reason": "x"}),
        (f"{BASE}/{grant_id}/revoke", {"reason": "x"}),
    ):
        denied = post(client, d35["delegator"], path, body, org=d35["org"])
        assert denied.status_code == 409, (path, denied.content)


def test_suspend_pending_grant_rejected_and_reason_required(d35, client):
    grant_id = create_standard(d35, client).json()["id"]
    response = post(
        client, d35["delegator"], f"{BASE}/{grant_id}/suspend",
        {"reason": "x"}, org=d35["org"],
    )
    assert response.status_code == 409
    post(client, d35["recipient"], f"{BASE}/{grant_id}/accept", org=d35["org"])
    response = post(
        client, d35["delegator"], f"{BASE}/{grant_id}/suspend", {}, org=d35["org"]
    )
    assert response.status_code == 400
    response = post(
        client, d35["delegator"], f"{BASE}/{grant_id}/revoke", {}, org=d35["org"]
    )
    assert response.status_code == 400


def test_recipient_withdraw_is_distinct_and_recipient_cannot_admin_revoke(d35, client):
    grant_id = _active_standard_grant(d35, client)
    admin_attempt = post(
        client, d35["recipient"], f"{BASE}/{grant_id}/revoke",
        {"reason": "mine"}, org=d35["org"],
    )
    assert admin_attempt.status_code == 403, admin_attempt.content
    withdrawn = post(
        client, d35["recipient"], f"{BASE}/{grant_id}/withdraw",
        {"reason": "Cannot cover"}, org=d35["org"],
    )
    assert withdrawn.status_code == 200, withdrawn.content
    assert withdrawn.json()["status"] == "withdrawn"
    assert evaluate_recipient(d35).allowed is False
    assert AuditEvent.objects.filter(
        tenant=d35["tenant"], action="authorization.delegation_grant.withdrawn"
    ).exists()


def test_stale_expected_version_conflicts(d35, client):
    grant_id = create_standard(d35, client).json()["id"]
    response = post(
        client, d35["recipient"], f"{BASE}/{grant_id}/accept",
        {"expected_version": 999}, org=d35["org"],
    )
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "version_conflict"
    assert grant_row(d35, grant_id).status == "pending"


# --- visibility / audit ---------------------------------------------------------


def test_list_visibility_and_filters(d35, client):
    standard = _active_standard_grant(d35, client)
    sensitive = create_standard(
        d35, client, permission_codes=["organization.site.create"],
        recipient_membership_id=str(d35["outsider_tm"].id),
    ).json()
    # outsider sees only the grant intended for them, not the delegator's other grant
    outsider_list = get(client, d35["outsider"], BASE, org=d35["org"]).json()["results"]
    assert [g["id"] for g in outsider_list] == [sensitive["id"]]
    # manager sees both; filters narrow
    all_list = get(client, d35["delegator"], BASE, org=d35["org"]).json()["results"]
    assert {g["id"] for g in all_list} == {standard, sensitive["id"]}
    active_only = get(
        client, d35["delegator"], f"{BASE}?status=active", org=d35["org"]
    ).json()["results"]
    assert [g["id"] for g in active_only] == [standard]
    sensitive_only = get(
        client, d35["delegator"], f"{BASE}?sensitive=true", org=d35["org"]
    ).json()["results"]
    assert [g["id"] for g in sensitive_only] == [sensitive["id"]]


def test_cross_tenant_detail_probe_is_404(d35, client):
    grant_id = _active_standard_grant(d35, client)
    # Probe from the other tenant's context (no organization selector):
    # the grant simply does not exist there.
    response = get(
        client, d35["other_user"], f"{BASE}/{grant_id}",
        tenant_id=str(d35["other_tenant"].id),
    )
    assert response.status_code == 404, response.content


def test_lifecycle_audit_and_outbox_are_direct_and_consistent(d35, client):
    grant_id = _active_standard_grant(d35, client)
    post(
        client, d35["delegator"], f"{BASE}/{grant_id}/suspend",
        {"reason": "pause"}, org=d35["org"],
    )
    actions = set(
        AuditEvent.objects.filter(
            tenant=d35["tenant"], target_type="delegation_grant", target_id=str(grant_id)
        ).values_list("action", flat=True)
    )
    assert {
        "authorization.delegation_grant.create",
        "authorization.delegation_grant.accepted",
        "authorization.delegation_grant.activated",
        "authorization.delegation_grant.suspended",
    } <= actions
    # lifecycle actions are the actor's own direct actions: no acting-as
    events = AuditEvent.objects.filter(tenant=d35["tenant"], target_type="delegation_grant")
    assert all(
        e.acting_for_id is None and e.delegation_id is None and e.delegation_grant_id is None
        for e in events
    )
    outbox_types = set(
        OutboxEvent.objects.filter(
            tenant=d35["tenant"], aggregate_type="delegation_grant"
        ).values_list("event_type", flat=True)
    )
    assert {
        "authorization.delegation_grant.created",
        "authorization.delegation_grant.accepted",
        "authorization.delegation_grant.activated",
        "authorization.delegation_grant.suspended",
    } <= outbox_types
