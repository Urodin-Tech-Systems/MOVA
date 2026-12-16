"""Increment 1.2-D3.4: DelegationGrant evaluator integration.

SQLite proves application logic; PostgreSQL RLS evidence for the new
audit FK lives in tests/security/test_d3_4_audit_rls.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.audit.service import record_audit_event
from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_scope,
    ensure_system_roles,
)
from platform_core.authorization.models import (
    Delegation,
    DelegationGrant,
    DelegationGrantPermission,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.authorization.services import evaluate_authorization, explain_grants
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization, OrganizationalUnit
from platform_core.organizations.structure_service import create_unit, ensure_root_unit
from platform_core.tenants.models import Tenant


@pytest.fixture()
def d34(db):
    tenant = Tenant.objects.create(name="D34 Tenant", slug="d34-tenant")
    org = Organization.objects.create(tenant=tenant, name="D34 Org", code="D34ORG")
    org2 = Organization.objects.create(tenant=tenant, name="D34 Org2", code="D34OR2")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        om = OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm, om

    delegator, delegator_tm, delegator_om = make_user("d34-delegator@mova.local")
    recipient, recipient_tm, recipient_om = make_user("d34-recipient@mova.local")
    roles = ensure_system_roles(tenant)
    source_tenant = ensure_assignment(
        tenant, delegator_tm, roles["owner"], scope_type="tenant"
    )
    root = ensure_root_unit(org)
    division = create_unit(
        organization=org, actor=delegator, code="DIV", name="Division",
        unit_type_code="division", parent_unit=root,
    )
    department = create_unit(
        organization=org, actor=delegator, code="DEPT", name="Department",
        unit_type_code="department", parent_unit=division,
    )
    team = create_unit(
        organization=org, actor=delegator, code="TEAM", name="Team",
        unit_type_code="unit", parent_unit=department,
    )
    return {
        "tenant": tenant, "org": org, "org2": org2,
        "delegator": delegator, "delegator_tm": delegator_tm, "delegator_om": delegator_om,
        "recipient": recipient, "recipient_tm": recipient_tm, "recipient_om": recipient_om,
        "roles": roles, "source_tenant": source_tenant,
        "division": division, "department": department, "team": team,
    }


def make_grant(data, codes=("organization.site.create",), **overrides):
    now = timezone.now()
    kwargs = {
        "tenant": data["tenant"],
        "delegator": data["delegator"],
        "delegator_membership": data["delegator_tm"],
        "recipient": data["recipient"],
        "recipient_membership": data["recipient_tm"],
        "source_assignment": data["source_tenant"],
        "scope": data["source_tenant"].scope,
        "status": DelegationGrant.Status.ACTIVE,
        "acceptance_required": True,
        "accepted_by": data["recipient"],
        "accepted_at": now,
        "effective_from": now - timedelta(hours=1),
        "expires_at": now + timedelta(days=30),
        "reason": "Cover",
        "created_by": data["delegator"],
    }
    kwargs.update(overrides)
    grant = DelegationGrant.objects.create(**kwargs)
    for code in codes:
        DelegationGrantPermission.objects.create(
            tenant=data["tenant"], grant=grant,
            permission=Permission.objects.get(code=code),
        )
    return grant


def evaluate(data, code="organization.site.create", **kwargs):
    kwargs.setdefault("user", data["recipient"])
    kwargs.setdefault("tenant", data["tenant"])
    kwargs.setdefault("organization", data["org"])
    kwargs.setdefault("membership", data["recipient_tm"])
    kwargs.setdefault("organization_membership", data["recipient_om"])
    return evaluate_authorization(permission_code=code, **kwargs)


# --- Positive paths --------------------------------------------------------

def test_active_accepted_grant_authorizes_and_attributes(d34, client):
    grant = make_grant(d34)
    decision = evaluate(d34)
    assert decision.allowed and decision.source_kind == "delegation_grant"
    assert decision.delegation_grant_id == str(grant.id)
    assert decision.acting_for_user_id == str(d34["delegator"].id)
    assert decision.delegation_id == ""
    # Full request pipeline -> audit attribution.
    client.force_login(d34["recipient"])
    response = client.post(
        "/api/v1/sites", data={"name": "D34S", "code": "D34S"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert response.status_code == 201, response.content
    event = AuditEvent.objects.filter(
        tenant=d34["tenant"], action="organization.site.create"
    ).latest("created_at")
    assert event.actor_id == d34["recipient"].id
    assert event.acting_for_id == d34["delegator"].id
    assert event.delegation_grant_id == grant.id
    assert event.delegation_id is None


def test_multiple_grants_and_unit_scope_within_boundary(d34):
    division_scope = ensure_scope(d34["tenant"], "unit", unit=d34["division"])
    team_scope = ensure_scope(d34["tenant"], "unit", unit=d34["team"])
    make_grant(
        d34, codes=("organization.site.read",), scope=division_scope,
    )
    decision = evaluate(
        d34, code="organization.site.read", target_unit=d34["team"]
    )
    assert decision.allowed  # read inherits below delegated unit scope
    assert evaluate(d34, code="organization.site.read").allowed is False  # no target unit
    # A second, independent grant (tenant scope) also works.
    make_grant(d34, codes=("organization.site.read",))
    assert evaluate(d34, code="organization.site.read").allowed is True
    _ = team_scope


def test_valid_legacy_delegation_still_works(d34, client):
    Delegation.objects.create(
        tenant=d34["tenant"], from_assignment=d34["source_tenant"],
        to_membership=d34["recipient_tm"], created_by=d34["delegator"],
    )
    assert evaluate(d34).source_kind == "legacy_delegation"
    client.force_login(d34["recipient"])
    response = client.post(
        "/api/v1/sites", data={"name": "D34L", "code": "D34L"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert response.status_code == 201, response.content
    event = AuditEvent.objects.filter(
        tenant=d34["tenant"], action="organization.site.create"
    ).latest("created_at")
    assert event.delegation_id is not None and event.delegation_grant_id is None
    assert event.acting_for_id == d34["delegator"].id


def test_mixed_legacy_and_new_attribution_is_deterministic_single_ref(d34, client):
    legacy = Delegation.objects.create(
        tenant=d34["tenant"], from_assignment=d34["source_tenant"],
        to_membership=d34["recipient_tm"], created_by=d34["delegator"],
    )
    grant = make_grant(d34)
    client.force_login(d34["recipient"])
    response = client.post(
        "/api/v1/sites", data={"name": "D34M", "code": "D34M"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert response.status_code == 201, response.content
    event = AuditEvent.objects.filter(
        tenant=d34["tenant"], action="organization.site.create"
    ).latest("created_at")
    refs = [event.delegation_id, event.delegation_grant_id]
    assert sum(r is not None for r in refs) == 1  # exactly one reference
    assert event.acting_for_id == d34["delegator"].id
    assert (event.delegation_id or event.delegation_grant_id) in (legacy.id, grant.id)


def test_direct_sufficient_not_misattributed(d34, client):
    make_grant(d34)
    ensure_assignment(
        d34["tenant"], d34["recipient_tm"], d34["roles"]["owner"], scope_type="tenant"
    )
    client.force_login(d34["recipient"])
    response = client.post(
        "/api/v1/sites", data={"name": "D34D", "code": "D34D"},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert response.status_code == 201, response.content
    event = AuditEvent.objects.filter(
        tenant=d34["tenant"], action="organization.site.create"
    ).latest("created_at")
    assert event.acting_for_id is None
    assert event.delegation_id is None and event.delegation_grant_id is None


# --- Negative lifecycle/source cases --------------------------------------

def test_pending_and_unaccepted_grants_denied(d34):
    now = timezone.now()
    make_grant(d34, status=DelegationGrant.Status.PENDING, accepted_by=None, accepted_at=None)
    assert evaluate(d34).allowed is False
    # D3.5: an unaccepted-active row is now impossible at the DB layer
    # (ck_dgrant_active_requires_acceptance); the evaluator path for
    # acceptance-missing remains covered by the pending denial above.
    from django.db import IntegrityError, transaction

    with transaction.atomic(), pytest.raises(IntegrityError):
        DelegationGrant.objects.update(status=DelegationGrant.Status.ACTIVE)
    DelegationGrant.objects.update(accepted_by=d34["recipient"], accepted_at=now)
    assert evaluate(d34).allowed is False  # accepted but still pending
    DelegationGrant.objects.update(status=DelegationGrant.Status.ACTIVE)
    assert evaluate(d34).allowed is True


@pytest.mark.parametrize("status", ["suspended", "revoked", "expired"])
def test_non_active_grant_statuses_denied(d34, status):
    make_grant(d34, status=status)
    assert evaluate(d34).allowed is False


def test_effective_window_boundaries(d34):
    now = timezone.now()
    grant = make_grant(d34, effective_from=now, expires_at=now + timedelta(days=1))
    assert evaluate(d34, now=grant.effective_from).allowed is True
    assert evaluate(d34, now=grant.expires_at).allowed is False  # at expiry: denied
    assert evaluate(d34, now=grant.effective_from - timedelta(seconds=1)).allowed is False


def test_permission_outside_subset_denied(d34):
    make_grant(d34, codes=("organization.site.read",))
    assert evaluate(d34, code="organization.site.create").allowed is False
    assert evaluate(d34, code="organization.site.read").allowed is True


def test_scope_outside_grant_denied_and_boundary_blocks_sensitive(d34):
    # Grant scope = division; department (between division and team) is a
    # sensitive boundary. Inherited sensitive reach into team is blocked,
    # while inherited non-sensitive read still passes.
    OrganizationalUnit.objects.filter(id=d34["department"].id).update(sensitive_boundary=True)
    division_scope = ensure_scope(d34["tenant"], "unit", unit=d34["division"])
    make_grant(
        d34, codes=("organization.site.create", "organization.site.read"),
        scope=division_scope,
    )
    assert evaluate(d34, target_unit=d34["team"]).allowed is False
    assert evaluate(d34, code="organization.site.read", target_unit=d34["team"]).allowed is True


def test_wrong_tenant_and_wrong_organization_denied(d34):
    other_tenant = Tenant.objects.create(name="D34 Other", slug="d34-other")
    make_grant(d34, tenant=other_tenant)
    assert evaluate(d34).allowed is False
    DelegationGrant.objects.update(tenant=d34["tenant"], organization=d34["org2"])
    assert evaluate(d34).allowed is False  # grant org != context org


def test_source_authority_loss_stops_delegation(d34):
    ensure_permission_catalogue()
    role = Role.objects.create(tenant=d34["tenant"], code="d34-src", name="Src")
    rp = RolePermission.objects.create(
        tenant=d34["tenant"], role=role,
        permission=Permission.objects.get(code="organization.site.create"),
    )
    assignment = ensure_assignment(
        d34["tenant"], d34["delegator_tm"], role, scope_type="tenant"
    )
    make_grant(d34, source_assignment=assignment, scope=assignment.scope)
    assert evaluate(d34).allowed is True
    # Delegator loses the underlying permission.
    rp.delete()
    assert evaluate(d34).allowed is False
    # Restore permission, then suspend the source assignment.
    RolePermission.objects.create(tenant=d34["tenant"], role=role, permission=rp.permission)
    assert evaluate(d34).allowed is True
    assignment.status = RoleAssignment.Status.SUSPENDED
    assignment.save(update_fields=["status"])
    assert evaluate(d34).allowed is False
    # Restore assignment, archive the role.
    assignment.status = RoleAssignment.Status.ACTIVE
    assignment.save(update_fields=["status"])
    role.status = Role.Status.ARCHIVED
    role.save(update_fields=["status"])
    assert evaluate(d34).allowed is False


def test_inactive_memberships_and_org_relationship_denied(d34):
    make_grant(d34)
    assert evaluate(d34).allowed is True
    d34["delegator_om"].delete()
    assert evaluate(d34).allowed is False  # delegator no longer member of org


def test_substituted_source_assignment_denied_no_chaining(d34):
    # A third user's assignment substituted as the delegator's source must
    # not authorize the recipient (no chaining/substitution).
    third = User.objects.create_user(email="d34-third@mova.local", password="test-pass")
    third_tm = TenantMembership.objects.create(
        tenant=d34["tenant"], user=third, role="owner"
    )
    OrganizationMembership.objects.create(
        tenant=d34["tenant"], organization=d34["org"], user=third, role="owner"
    )
    third_assignment = ensure_assignment(
        d34["tenant"], third_tm, d34["roles"]["owner"], scope_type="tenant"
    )
    make_grant(d34, source_assignment=third_assignment, scope=third_assignment.scope)
    assert evaluate(d34, code="organization.site.read").allowed is False
    assert evaluate(d34).allowed is False


def test_platform_permission_in_grant_denied(d34):
    platform = Permission.objects.filter(code="platform.support.access").first()
    if platform is None:
        pytest.skip("platform permission not seeded")
    grant = make_grant(d34, codes=())
    DelegationGrantPermission.objects.create(
        tenant=d34["tenant"], grant=grant, permission=platform
    )
    assert evaluate(d34, code="platform.support.access").allowed is False


# --- Governance boundary (D3.1 direct-only preserved) ----------------------

def test_delegated_grant_cannot_satisfy_direct_only_role_management(d34, client):
    make_grant(d34, codes=("authorization.role.manage", "authorization.role.read"))
    # Ordinary delegated permission works...
    assert evaluate(d34, code="authorization.role.read").allowed is True
    # ...but role creation is direct-only: delegated authority must not pass.
    client.force_login(d34["recipient"])
    response = client.post(
        "/api/v1/roles",
        data={"code": "d34-evil", "name": "Evil", "permission_codes": []},
        content_type="application/json",
        HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert response.status_code == 403, response.content
    # include_delegation=False excludes new grants exactly like legacy.
    decision = evaluate(
        d34, code="authorization.role.manage", include_delegation=False
    )
    assert decision.allowed is False


def test_checker_authorized_rejects_delegated_only_checker(d34):
    from platform_core.authorization.governance import checker_authorized, propose_change
    from platform_core.authorization.models import GovernanceChange
    from platform_core.tenants.context import tenant_context

    with tenant_context(d34["tenant"].id, d34["org"].id):
        change = propose_change(
            tenant=d34["tenant"], organization=d34["org"],
            change_type=GovernanceChange.ChangeType.ROLE_CREATE,
            target_type="role", target_id="",
            before=None,
            after={
                "code": "d34-gov", "name": "Gov",
                "permission_codes": ["organization.site.read"],
            },
            maker=d34["delegator"], reason="test",
        )
    make_grant(d34, codes=("authorization.role.manage",))
    assert checker_authorized(change, d34["recipient"]) is False


# --- Audit service validation for the new grant ----------------------------

def test_audit_service_new_grant_validation(d34):
    grant = make_grant(d34)
    event = record_audit_event(
        tenant=d34["tenant"], actor=d34["recipient"], action="x.y",
        delegation_grant_id=grant.id,
    )
    assert event.acting_for_id == d34["delegator"].id
    assert event.delegation_grant_id == grant.id and event.delegation_id is None
    with pytest.raises(ValueError):  # mismatched acting_for
        record_audit_event(
            tenant=d34["tenant"], actor=d34["recipient"], action="x.y",
            delegation_grant_id=grant.id, acting_for_user_id=d34["recipient"].id,
        )
    legacy = Delegation.objects.create(
        tenant=d34["tenant"], from_assignment=d34["source_tenant"],
        to_membership=d34["recipient_tm"], created_by=d34["delegator"],
    )
    with pytest.raises(ValueError):  # both references
        record_audit_event(
            tenant=d34["tenant"], actor=d34["recipient"], action="x.y",
            delegation_id=legacy.id, delegation_grant_id=grant.id,
        )
    other_tenant = Tenant.objects.create(name="D34 Audit Other", slug="d34-audit-other")
    cross = make_grant(d34, tenant=other_tenant)
    with pytest.raises(ValueError):  # cross-tenant
        record_audit_event(
            tenant=d34["tenant"], actor=d34["recipient"], action="x.y",
            delegation_grant_id=cross.id,
        )
    expired_grant = make_grant(
        d34, effective_from=timezone.now() - timedelta(days=2),
        expires_at=timezone.now() - timedelta(days=1),
    )
    with pytest.raises(ValueError):  # expired grant cannot be attributed
        record_audit_event(
            tenant=d34["tenant"], actor=d34["recipient"], action="x.y",
            delegation_grant_id=expired_grant.id,
        )
    # Explicit direct forcing still records NULLs.
    direct = record_audit_event(
        tenant=d34["tenant"], actor=d34["recipient"], action="x.direct",
        acting_for_user_id=None, delegation_id=None, delegation_grant_id=None,
    )
    assert direct.acting_for_id is None and direct.delegation_grant_id is None


def test_context_reset_after_failed_request(d34, client):
    make_grant(d34)
    client.force_login(d34["recipient"])
    bad = client.post(
        "/api/v1/sites", data={"code": "ONLYCODE"},  # missing name -> 400
        content_type="application/json", HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert bad.status_code == 400
    client.force_login(d34["delegator"])
    ok = client.post(
        "/api/v1/sites", data={"name": "D34OK", "code": "D34OK"},
        content_type="application/json", HTTP_X_ORGANIZATION_ID=str(d34["org"].id),
    )
    assert ok.status_code == 201, ok.content
    event = AuditEvent.objects.filter(
        tenant=d34["tenant"], action="organization.site.create", actor=d34["delegator"]
    ).latest("created_at")
    assert event.acting_for_id is None and event.delegation_grant_id is None


# --- Effective access + query behaviour ------------------------------------

def test_explain_grants_tags_delegation_grant(d34):
    grant = make_grant(d34, codes=("organization.site.read",))
    explained = explain_grants(
        user=d34["recipient"], tenant=d34["tenant"], membership=d34["recipient_tm"],
        organization=d34["org"], organization_membership=d34["recipient_om"],
    )
    rows = [g for g in explained["grants"] if g["permission_code"] == "organization.site.read"]
    assert any(
        g["source_kind"] == "delegation_grant" and g["delegation_grant_id"] == str(grant.id)
        for g in rows
    )


def test_evaluation_query_count_does_not_grow_per_grant(d34):
    make_grant(d34, codes=("organization.site.read",))
    with CaptureQueriesContext(connection) as one:
        assert evaluate(d34, code="organization.site.read").allowed
    make_grant(d34, codes=("organization.site.read",))
    make_grant(d34, codes=("organization.site.read",))
    with CaptureQueriesContext(connection) as three:
        assert evaluate(d34, code="organization.site.read").allowed
    assert len(three) - len(one) <= 4
    assert len(three) < 30
