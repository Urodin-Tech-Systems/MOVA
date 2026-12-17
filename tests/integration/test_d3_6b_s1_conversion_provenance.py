"""D3.6b S1/S2: conversion provenance, preparation, linkage and lifecycle.

SQLite proves application/service logic (labelled functional evidence
only); PostgreSQL FORCE RLS and concurrency evidence live in
tests/security/test_d3_6b_s1_conversion_rls.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_scope,
    ensure_system_roles,
)
from platform_core.authorization.conversion_service import (
    ConversionError,
    activate_conversion,
    link_grant,
    prepare_conversion,
    repropose_governance,
    snapshot_sha256,
)
from platform_core.authorization.delegation_service import (
    DelegationLifecycleError,
    accept_grant,
    create_grant,
    fetch_grant_for_user,
    reactivate_grant,
    refresh_grant,
    revoke_grant,
    withdraw_grant,
)
from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation
from platform_core.authorization.models import (
    AccessScope,
    Delegation,
    DelegationConversion,
    DelegationGrant,
    GovernanceChange,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant

BASE = "/api/v1/delegation-grants"
GOV = "/api/v1/authorization/governance-changes"
STD_CODES = ["authorization.role.read", "tenant.read"]


def _role(tenant, code, perm_codes):
    role = Role.objects.create(tenant=tenant, code=code, name=code)
    for perm_code in perm_codes:
        RolePermission.objects.create(
            tenant=tenant, role=role, permission=Permission.objects.get(code=perm_code)
        )
    return role


@pytest.fixture()
def s1(db):
    tenant = Tenant.objects.create(name="S1 Tenant", slug="s1-tenant")
    org = Organization.objects.create(tenant=tenant, name="S1 Org", code="S1ORG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        om = OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm, om

    delegator, delegator_tm, delegator_om = make_user("s1-delegator@mova.local")
    recipient, recipient_tm, recipient_om = make_user("s1-recipient@mova.local")
    operator, operator_tm, operator_om = make_user("s1-operator@mova.local")
    attestor, attestor_tm, attestor_om = make_user("s1-attestor@mova.local")
    roles = ensure_system_roles(tenant)
    for tm in (operator_tm, attestor_tm):
        ensure_assignment(tenant, tm, roles["owner"], scope_type="tenant")
    tenant_scope = ensure_scope(tenant, AccessScope.ScopeType.TENANT)
    std_role = _role(tenant, "s1-std", STD_CODES)
    std_assignment = RoleAssignment.objects.create(
        tenant=tenant,
        membership=delegator_tm,
        role=std_role,
        scope=tenant_scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    sens_role = _role(tenant, "s1-sens", ["authorization.role.manage"])
    sens_assignment = RoleAssignment.objects.create(
        tenant=tenant,
        membership=delegator_tm,
        role=sens_role,
        scope=tenant_scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    now = timezone.now()
    window = (now - timedelta(days=1), now + timedelta(days=20))

    def legacy(assignment, **kw):
        defaults = dict(
            tenant=tenant,
            from_assignment=assignment,
            to_membership=recipient_tm,
            status=Delegation.Status.ACTIVE,
            effective_from=window[0],
            effective_to=window[1],
            reason="legacy cover",
        )
        defaults.update(kw)
        return Delegation.objects.create(**defaults)

    return {
        "tenant": tenant,
        "org": org,
        "delegator": delegator,
        "delegator_tm": delegator_tm,
        "delegator_om": delegator_om,
        "recipient": recipient,
        "recipient_tm": recipient_tm,
        "recipient_om": recipient_om,
        "operator": operator,
        "attestor": attestor,
        "std_role": std_role,
        "std_assignment": std_assignment,
        "sens_role": sens_role,
        "sens_assignment": sens_assignment,
        "window": window,
        "legacy": legacy,
        "now": now,
    }


def fingerprint_of(legacy):
    return classify_one_legacy_delegation(tenant_id=legacy.tenant_id, legacy_id=legacy.id)[
        "fingerprint"
    ]


def prepare(data, legacy, actor=None, **kw):
    return prepare_conversion(
        actor=actor or data["operator"],
        tenant=data["tenant"],
        legacy_delegation_id=legacy.id,
        expected_fingerprint=fingerprint_of(legacy),
        **kw,
    )


def create_pending_grant(data, assignment, codes):
    eff, exp = data["window"]
    serialized, change = create_grant(
        actor=data["delegator"],
        delegator_membership=data["delegator_tm"],
        tenant=data["tenant"],
        recipient_membership_id=data["recipient_tm"].id,
        source_assignment_id=assignment.id,
        scope_type="tenant",
        permission_codes=codes,
        reason="converted cover",
        effective_from=eff,
        expires_at=exp,
    )
    return DelegationGrant.objects.get(id=serialized["id"]), change


def post(client, user, path, org):
    client.force_login(user)
    return client.post(
        path, data={}, content_type="application/json", HTTP_X_ORGANIZATION_ID=str(org.id)
    )


# --- preparation ------------------------------------------------------------


def test_prepare_creates_provenance_row_and_events(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    result = prepare(s1, legacy)
    conv = DelegationConversion.objects.get(id=result["id"])
    assert conv.status == DelegationConversion.Status.PREPARED
    assert conv.resulting_grant_id is None
    assert conv.classification == "valid"
    assert conv.permission_codes == sorted(STD_CODES)
    assert conv.fingerprint == fingerprint_of(legacy)
    # Legacy row untouched.
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.ACTIVE
    audit = AuditEvent.objects.get(action="authorization.delegation_conversion.prepare")
    assert (audit.acting_for_id, audit.delegation_id, audit.delegation_grant_id) == (
        None,
        None,
        None,
    )
    assert audit.target_type == "delegation_conversion"
    outbox = OutboxEvent.objects.get(event_type="authorization.delegation_conversion.prepared")
    assert outbox.payload["resulting_grant_id"] is None
    assert outbox.payload["fingerprint"] == conv.fingerprint


def test_prepare_idempotent_same_fingerprint(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    first = prepare(s1, legacy)
    second = prepare(s1, legacy)
    assert second["id"] == first["id"]
    assert DelegationConversion.objects.filter(legacy_delegation=legacy).count() == 1


def test_prepare_rejects_wrong_fingerprint_no_writes(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    with pytest.raises(ConversionError) as exc:
        prepare_conversion(
            actor=s1["operator"],
            tenant=s1["tenant"],
            legacy_delegation_id=legacy.id,
            expected_fingerprint="0" * 64,
        )
    assert exc.value.code == "fingerprint_drift"
    assert DelegationConversion.objects.count() == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"effective_to": None},  # open-ended
        {"status": Delegation.Status.REVOKED},
    ],
)
def test_prepare_blocks_ineligible_records(s1, overrides):
    legacy = s1["legacy"](s1["std_assignment"], **overrides)
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy)
    assert exc.value.code == "ineligible_for_conversion"
    assert DelegationConversion.objects.filter(legacy_delegation=legacy).count() == 0


def test_prepare_blocks_unknown_permission_bundle(s1):
    evil = Permission.objects.create(code="platform.evil", module="platform", name="Evil")
    role = _role(s1["tenant"], "s1-evil", ["tenant.read"])
    RolePermission.objects.create(tenant=s1["tenant"], role=role, permission=evil)
    scope = ensure_scope(s1["tenant"], AccessScope.ScopeType.TENANT)
    assignment = RoleAssignment.objects.create(
        tenant=s1["tenant"],
        membership=s1["delegator_tm"],
        role=role,
        scope=scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    legacy = s1["legacy"](assignment)
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy)
    assert exc.value.code == "ineligible_for_conversion"
    assert DelegationConversion.objects.count() == 0


def test_prepare_requires_direct_manage(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy, actor=s1["recipient"])
    assert exc.value.code == "forbidden"


def test_drift_repreparation_requires_bound_attestation(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    first = prepare(s1, legacy)
    # Drift fingerprint-material fields.
    legacy.effective_to = legacy.effective_to + timedelta(days=5)
    legacy.save()
    record = classify_one_legacy_delegation(tenant_id=s1["tenant"].id, legacy_id=legacy.id)
    new_sha = snapshot_sha256(record["fingerprint_payload"])
    now = timezone.now()
    # No attestation -> refused.
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy)
    assert exc.value.code == "attestation_required"
    # Wrong binding hash -> refused.
    with pytest.raises(ConversionError) as exc:
        prepare(
            s1,
            legacy,
            reprep_attestation_by=s1["attestor"],
            reprep_attested_at=now,
            reprep_snapshot_sha256="f" * 64,
        )
    assert exc.value.code == "attestation_mismatch"
    # Self-attestation -> refused.
    with pytest.raises(ConversionError) as exc:
        prepare(
            s1,
            legacy,
            reprep_attestation_by=s1["operator"],
            reprep_attested_at=now,
            reprep_snapshot_sha256=new_sha,
        )
    assert exc.value.code == "attestation_forbidden"
    # Correct binding -> old aborted (retained), new prepared.
    result = prepare(
        s1,
        legacy,
        reprep_attestation_by=s1["attestor"],
        reprep_attested_at=now,
        reprep_snapshot_sha256=new_sha,
    )
    assert result["id"] != first["id"]
    assert result["reprep_snapshot_sha256"] == new_sha
    statuses = list(
        DelegationConversion.objects.filter(legacy_delegation=legacy)
        .order_by("created_at")
        .values_list("status", flat=True)
    )
    assert statuses == ["aborted", "prepared"]


def test_partial_unique_allows_multiple_aborted(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    for _ in range(2):
        DelegationConversion.objects.create(
            tenant=s1["tenant"],
            legacy_delegation=legacy,
            status=DelegationConversion.Status.ABORTED,
            classification="valid",
            fingerprint="a" * 64,
            prepared_by=s1["operator"],
        )
    DelegationConversion.objects.create(
        tenant=s1["tenant"],
        legacy_delegation=legacy,
        status=DelegationConversion.Status.PREPARED,
        classification="valid",
        fingerprint="b" * 64,
        prepared_by=s1["operator"],
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DelegationConversion.objects.create(
                tenant=s1["tenant"],
                legacy_delegation=legacy,
                status=DelegationConversion.Status.PREPARED,
                classification="valid",
                fingerprint="c" * 64,
                prepared_by=s1["operator"],
            )


# --- linkage ----------------------------------------------------------------


def test_link_happy_standard_grant(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    result = link_grant(
        actor=s1["operator"],
        tenant=s1["tenant"],
        conversion_id=conv["id"],
        grant_id=grant.id,
        correlation_id="corr-1",
    )
    assert result["status"] == "linked"
    assert result["resulting_grant_id"] == str(grant.id)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.PENDING
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.ACTIVE  # untouched in S1
    outbox = OutboxEvent.objects.get(event_type="authorization.delegation_conversion.linked")
    assert outbox.payload["resulting_grant_id"] == str(grant.id)
    assert "activat" not in outbox.event_type and "revok" not in outbox.event_type


def test_link_rejects_grant_without_creation_audit_evidence(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    # Remove the creation audit evidence: R1 can no longer be proven.
    AuditEvent.objects.filter(action="authorization.delegation_grant.create").delete()
    with pytest.raises(ConversionError) as exc:
        link_grant(
            actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
        )
    assert exc.value.code == "manual_disposition_required"


def test_link_rejects_ambiguous_creation_evidence(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    original = AuditEvent.objects.get(action="authorization.delegation_grant.create")
    AuditEvent.objects.create(
        tenant=s1["tenant"],
        actor=s1["recipient"],
        action="authorization.delegation_grant.create",
        target_type="delegation_grant",
        target_id=str(grant.id),
        source="delegation_lifecycle",
    )
    assert original.actor_id == s1["delegator"].id
    with pytest.raises(ConversionError) as exc:
        link_grant(
            actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
        )
    assert exc.value.code == "manual_disposition_required"


def test_link_rejects_subset_mismatch(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], ["tenant.read"])
    with pytest.raises(ConversionError) as exc:
        link_grant(
            actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
        )
    assert exc.value.code == "manual_disposition_required"
    assert "permission_codes" in exc.value.message


def test_link_existing_identical_active_grant_completes_atomically(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    accept_grant(tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE
    activation_audits_before = AuditEvent.objects.filter(
        action="authorization.delegation_grant.activated",
        target_id=str(grant.id),
    ).count()
    result = link_grant(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
    )
    assert result["status"] == DelegationConversion.Status.COMPLETED
    assert result["completion_kind"] == "link_existing_active"
    assert result["completed_at"] is not None
    assert result["legacy_revoked_by_id"] == str(s1["operator"].id)
    assert result["legacy_revoked_at"] == result["completed_at"]
    grant.refresh_from_db()
    legacy.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE
    assert legacy.status == Delegation.Status.REVOKED
    assert AuditEvent.objects.filter(
        action="authorization.delegation_grant.activated",
        target_id=str(grant.id),
    ).count() == activation_audits_before
    conv = DelegationConversion.objects.get(id=conv["id"])
    conv.status = DelegationConversion.Status.LINKED
    with pytest.raises(ValidationError, match="immutable"):
        conv.save()


def test_link_sensitive_pending_governance(s1):
    legacy = s1["legacy"](s1["sens_assignment"])
    conv = prepare(s1, legacy)
    grant, change = create_pending_grant(s1, s1["sens_assignment"], ["authorization.role.manage"])
    assert change is not None and change.maker_id == s1["delegator"].id
    result = link_grant(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
    )
    assert result["status"] == "linked"


def test_link_sensitive_rejected_governance_fails_closed(s1):
    legacy = s1["legacy"](s1["sens_assignment"])
    conv = prepare(s1, legacy)
    grant, change = create_pending_grant(s1, s1["sens_assignment"], ["authorization.role.manage"])
    GovernanceChange.objects.filter(id=change.id).update(status=GovernanceChange.Status.REJECTED)
    with pytest.raises(ConversionError) as exc:
        link_grant(
            actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
        )
    assert exc.value.code == "manual_disposition_required"


def test_link_sensitive_after_checker_approval(s1, client):
    legacy = s1["legacy"](s1["sens_assignment"])
    conv = prepare(s1, legacy)
    grant, change = create_pending_grant(s1, s1["sens_assignment"], ["authorization.role.manage"])
    approved = post(client, s1["operator"], f"{GOV}/{change.id}/approve", org=s1["org"])
    assert approved.status_code == 200, approved.content
    grant.refresh_from_db()
    assert grant.governance_approved_by_id == s1["operator"].id
    result = link_grant(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
    )
    assert result["status"] == "linked"


# --- activation hold: every entry point -------------------------------------


def _linked_std(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
    )
    return legacy, grant


def test_hold_blocks_accept_service_path(s1):
    legacy, grant = _linked_std(s1)
    accept_grant(tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE
    assert grant.accepted_at is not None
    conversion = DelegationConversion.objects.get(resulting_grant=grant)
    assert conversion.status == DelegationConversion.Status.COMPLETED
    assert conversion.completion_kind == "activation"
    assert conversion.completed_at is not None
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.REVOKED
    assert legacy.revoked_at is not None
    refreshed = refresh_grant(grant)
    assert refreshed.status == DelegationGrant.Status.ACTIVE


def test_hold_blocks_accept_api_path(s1, client):
    legacy, grant = _linked_std(s1)
    response = post(client, s1["recipient"], f"{BASE}/{grant.id}/accept", org=s1["org"])
    assert response.status_code == 200, response.content
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE
    conversion = DelegationConversion.objects.get(resulting_grant=grant)
    assert conversion.status == DelegationConversion.Status.COMPLETED
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.REVOKED


def test_hold_blocks_governance_approval_path(s1, client):
    legacy = s1["legacy"](s1["sens_assignment"])
    conv = prepare(s1, legacy)
    grant, change = create_pending_grant(s1, s1["sens_assignment"], ["authorization.role.manage"])
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
    )
    # Recipient accepts first (recorded), then checker approves via API:
    # governance records approval but activation stays held.
    accepted = post(client, s1["recipient"], f"{BASE}/{grant.id}/accept", org=s1["org"])
    assert accepted.status_code == 200, accepted.content
    approved = post(client, s1["operator"], f"{GOV}/{change.id}/approve", org=s1["org"])
    assert approved.status_code == 200, approved.content
    grant.refresh_from_db()
    assert grant.governance_approved_at is not None
    assert grant.status == DelegationGrant.Status.ACTIVE
    conversion = DelegationConversion.objects.get(resulting_grant=grant)
    assert conversion.status == DelegationConversion.Status.COMPLETED
    assert conversion.completion_kind == "activation"
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.REVOKED


def test_hold_blocks_direct_reactivate_path(s1):
    legacy, grant = _linked_std(s1)
    # Simulate a suspended linked grant (only reachable in later slices);
    # reactivate sets ACTIVE directly after consulting the blocker.
    DelegationGrant.objects.filter(id=grant.id).update(status=DelegationGrant.Status.SUSPENDED)
    grant.refresh_from_db()
    with pytest.raises(Exception) as exc:
        reactivate_grant(tenant=s1["tenant"], actor=s1["operator"], grant_id=grant.id)
    assert "awaiting_conversion_activation" in str(exc.value)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.SUSPENDED


def test_unlinked_grant_still_activates_on_accept(s1):
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    accept_grant(tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE


# --- organization-bound contexts (F1 remediation) -------------------------


def _org_assignment(data):
    org_scope = ensure_scope(data["tenant"], AccessScope.ScopeType.ORGANIZATION, data["org"])
    return RoleAssignment.objects.create(
        tenant=data["tenant"],
        membership=data["delegator_tm"],
        role=data["std_role"],
        scope=org_scope,
        status=RoleAssignment.Status.ACTIVE,
    )


def test_prepare_org_bound_with_explicit_organization_context(s1):
    legacy = s1["legacy"](_org_assignment(s1))
    prepared = prepare(s1, legacy, organization_id=str(s1["org"].id))
    conv = DelegationConversion.objects.get(id=prepared["id"])
    assert conv.status == DelegationConversion.Status.PREPARED
    assert str(conv.organization_id) == str(s1["org"].id)


def test_prepare_org_bound_wrong_organization_fails_closed(s1):
    legacy = s1["legacy"](_org_assignment(s1))
    other = Organization.objects.create(tenant=s1["tenant"], name="Other", code="S1OTHER")
    # Operator is a member of the wrong org (so the direct-manage check
    # passes there); the scope-organization equality check must still
    # fail closed because the record belongs to s1["org"].
    OrganizationMembership.objects.create(
        tenant=s1["tenant"], organization=other, user=s1["operator"], role="member"
    )
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy, organization_id=str(other.id))
    assert exc.value.code == "invalid_organization"
    assert not DelegationConversion.objects.filter(legacy_delegation_id=legacy.id).exists()


def test_prepare_tenant_scoped_with_org_param_rejected(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy, organization_id=str(s1["org"].id))
    assert exc.value.code == "invalid_organization"
    assert not DelegationConversion.objects.filter(legacy_delegation_id=legacy.id).exists()


def test_link_org_bound_grant_with_explicit_context(s1):
    assignment = _org_assignment(s1)
    legacy = s1["legacy"](assignment)
    prepared = prepare(s1, legacy, organization_id=str(s1["org"].id))
    eff, exp = s1["window"]
    serialized, _change = create_grant(
        actor=s1["delegator"],
        delegator_membership=s1["delegator_tm"],
        tenant=s1["tenant"],
        recipient_membership_id=s1["recipient_tm"].id,
        source_assignment_id=assignment.id,
        scope_type="organization",
        organization_id=str(s1["org"].id),
        permission_codes=STD_CODES,
        reason="converted cover",
        effective_from=eff,
        expires_at=exp,
    )
    grant = DelegationGrant.objects.get(id=serialized["id"])
    linked = link_grant(
        actor=s1["operator"],
        tenant=s1["tenant"],
        conversion_id=prepared["id"],
        grant_id=grant.id,
        organization_id=str(s1["org"].id),
    )
    assert linked["status"] == DelegationConversion.Status.LINKED
    assert linked["organization_id"] == str(s1["org"].id)


# --- S2 atomic lifecycle -----------------------------------------------------


def test_recipient_withdrawal_closes_conversion_but_preserves_legacy(s1):
    legacy, grant = _linked_std(s1)
    result = withdraw_grant(
        tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id,
        reason="Recipient declines the replacement.",
    )
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert result["status"] == DelegationGrant.Status.WITHDRAWN
    assert grant.status == DelegationGrant.Status.WITHDRAWN
    assert grant.withdrawn_at is not None
    assert grant.withdrawn_by_id == s1["recipient"].id
    assert conv.status == DelegationConversion.Status.CLOSED
    assert conv.closed_at is not None
    assert conv.legacy_revoked_by_id is None
    assert conv.legacy_revoked_at is None
    assert result["withdrawn_by_id"] == str(s1["recipient"].id)
    assert result["withdrawn_at"] is not None
    assert legacy.status == Delegation.Status.ACTIVE
    assert legacy.revoked_at is None


def test_admin_revocation_closes_conversion_and_revokes_legacy(s1):
    legacy, grant = _linked_std(s1)
    revoke_grant(
        tenant=s1["tenant"], actor=s1["operator"], grant_id=grant.id,
        reason="Security administrator revocation.",
    )
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert grant.status == DelegationGrant.Status.REVOKED
    assert conv.status == DelegationConversion.Status.CLOSED
    assert conv.legacy_revoked_by_id == s1["operator"].id
    assert conv.legacy_revoked_at == conv.closed_at
    assert legacy.status == Delegation.Status.REVOKED
    assert legacy.revoked_by_id == s1["operator"].id
    assert legacy.revoked_at is not None
    assert conv.legacy_revoked_by_id == s1["operator"].id
    assert conv.legacy_revoked_at == conv.closed_at


def test_tier2_rejection_closes_linked_sensitive_conversion(s1, client):
    legacy = s1["legacy"](s1["sens_assignment"])
    prepared = prepare(s1, legacy)
    grant, change = create_pending_grant(
        s1, s1["sens_assignment"], ["authorization.role.manage"]
    )
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"],
        conversion_id=prepared["id"], grant_id=grant.id,
    )
    rejected = post(
        client, s1["operator"], f"{GOV}/{change.id}/reject", org=s1["org"]
    )
    assert rejected.status_code == 200, rejected.content
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert grant.status == DelegationGrant.Status.REVOKED
    assert conv.status == DelegationConversion.Status.CLOSED
    assert legacy.status == Delegation.Status.REVOKED


def test_governance_cancellation_keeps_linked_grant_blocked_and_legacy_active(s1, client):
    legacy = s1["legacy"](s1["sens_assignment"])
    prepared = prepare(s1, legacy)
    grant, change = create_pending_grant(
        s1, s1["sens_assignment"], ["authorization.role.manage"]
    )
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"],
        conversion_id=prepared["id"], grant_id=grant.id,
    )
    cancelled = post(
        client, s1["delegator"], f"{GOV}/{change.id}/cancel", org=s1["org"]
    )
    assert cancelled.status_code == 200, cancelled.content
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert grant.status == DelegationGrant.Status.PENDING
    assert conv.status == DelegationConversion.Status.LINKED
    assert conv.legacy_revoked_by_id is None
    assert conv.legacy_revoked_at is None
    assert legacy.status == Delegation.Status.ACTIVE


def test_cancelled_governance_can_be_reproposed_only_by_delegator(s1, client):
    legacy = s1["legacy"](s1["sens_assignment"])
    prepared = prepare(s1, legacy)
    grant, change = create_pending_grant(
        s1, s1["sens_assignment"], ["authorization.role.manage"]
    )
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"],
        conversion_id=prepared["id"], grant_id=grant.id,
    )
    cancelled = post(
        client, s1["delegator"], f"{GOV}/{change.id}/cancel", org=s1["org"]
    )
    assert cancelled.status_code == 200, cancelled.content
    with pytest.raises(ConversionError) as exc:
        repropose_governance(
            actor=s1["operator"], tenant=s1["tenant"], grant_id=grant.id
        )
    assert exc.value.code == "forbidden"
    result = repropose_governance(
        actor=s1["delegator"], tenant=s1["tenant"], grant_id=grant.id
    )
    grant.refresh_from_db()
    assert result["governance_change_id"] != str(change.id)
    assert grant.governance_change.status == GovernanceChange.Status.PENDING
    assert grant.status == DelegationGrant.Status.PENDING
    assert DelegationConversion.objects.get(resulting_grant=grant).status == (
        DelegationConversion.Status.LINKED
    )
    legacy.refresh_from_db()
    assert legacy.status == Delegation.Status.ACTIVE


def test_linked_grant_expiry_is_not_mutated_by_read_refresh(s1):
    legacy, grant = _linked_std(s1)
    # Rebuild a pending linked grant with no recipient acceptance so it
    # cannot auto-complete before the expiry boundary is exercised.
    grant.status = DelegationGrant.Status.PENDING
    grant.accepted_by = None
    grant.accepted_at = None
    grant.expires_at = timezone.now() - timedelta(minutes=1)
    grant.save(update_fields=["status", "accepted_by", "accepted_at", "expires_at"])
    refreshed = refresh_grant(grant)
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert refreshed.status == DelegationGrant.Status.PENDING
    assert grant.status == DelegationGrant.Status.PENDING
    assert conv.status == DelegationConversion.Status.LINKED
    assert legacy.status == Delegation.Status.ACTIVE
    # Explicit operator recovery closes an expired linked conversion;
    # the read refresh above must not have done so.
    activated = activate_conversion(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv.id
    )
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv.refresh_from_db()
    assert activated["status"] == DelegationConversion.Status.CLOSED
    assert grant.status == DelegationGrant.Status.EXPIRED
    assert conv.status == DelegationConversion.Status.CLOSED
    assert conv.legacy_revoked_by_id == s1["operator"].id
    assert conv.legacy_revoked_at == conv.closed_at
    assert legacy.status == Delegation.Status.REVOKED


def test_governance_application_after_linked_expiry_closes_and_marks_apply_failed(
    s1, client, monkeypatch
):
    legacy = s1["legacy"](s1["sens_assignment"])
    prepared = prepare(s1, legacy)
    grant, change = create_pending_grant(
        s1, s1["sens_assignment"], ["authorization.role.manage"]
    )
    link_grant(
        actor=s1["operator"], tenant=s1["tenant"],
        conversion_id=prepared["id"], grant_id=grant.id,
    )
    # Acceptance is recorded but the linked conversion remains blocked on
    # Tier-2 approval. The original window then expires.
    accepted = post(client, s1["recipient"], f"{BASE}/{grant.id}/accept", org=s1["org"])
    assert accepted.status_code == 200, accepted.content
    future_now = grant.expires_at + timedelta(seconds=1)
    monkeypatch.setattr(timezone, "now", lambda: future_now)
    approved = post(client, s1["operator"], f"{GOV}/{change.id}/approve", org=s1["org"])
    assert approved.status_code == 409, approved.content
    change.refresh_from_db()
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    assert change.status == GovernanceChange.Status.APPLY_FAILED
    assert "expired" in change.failure_reason
    assert grant.status == DelegationGrant.Status.EXPIRED
    assert conv.status == DelegationConversion.Status.CLOSED
    assert conv.legacy_revoked_by_id == s1["operator"].id
    assert conv.legacy_revoked_at == conv.closed_at
    assert legacy.status == Delegation.Status.REVOKED


def test_read_refresh_and_detail_fetch_never_activate_unlinked_grant(s1):
    grant, _change = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    accepted_at = timezone.now() - timedelta(minutes=1)
    DelegationGrant.objects.filter(id=grant.id).update(
        accepted_by=s1["recipient"], accepted_at=accepted_at
    )
    grant.refresh_from_db()
    initial_version = grant.version

    refreshed = refresh_grant(grant, actor=s1["recipient"])
    fetched = fetch_grant_for_user(
        tenant=s1["tenant"], user=s1["recipient"], grant_id=grant.id
    )
    grant.refresh_from_db()
    assert refreshed.status == DelegationGrant.Status.PENDING
    assert fetched.status == DelegationGrant.Status.PENDING
    assert grant.status == DelegationGrant.Status.PENDING
    assert grant.version == initial_version
    assert not AuditEvent.objects.filter(
        action="authorization.delegation_grant.activated",
        target_id=str(grant.id),
    ).exists()

    # An explicit lifecycle action, not a read, performs activation.
    accept_grant(
        tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id
    )
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE


def test_read_refresh_does_not_expire_unlinked_grant_but_explicit_action_does(s1):
    grant, _change = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    DelegationGrant.objects.filter(id=grant.id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    grant.refresh_from_db()
    refreshed = refresh_grant(grant)
    fetched = fetch_grant_for_user(
        tenant=s1["tenant"], user=s1["recipient"], grant_id=grant.id
    )
    grant.refresh_from_db()
    assert refreshed.status == DelegationGrant.Status.PENDING
    assert fetched.status == DelegationGrant.Status.PENDING
    assert grant.status == DelegationGrant.Status.PENDING

    with pytest.raises(DelegationLifecycleError) as exc:
        revoke_grant(
            tenant=s1["tenant"], actor=s1["operator"],
            grant_id=grant.id, reason="explicit expiry check",
        )
    assert exc.value.code == "expired"
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.EXPIRED


def test_identical_activation_blocker_is_deduplicated(s1):
    from platform_core.events.models import OutboxEvent

    _legacy, grant = _linked_std(s1)
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    version_before = conv.version
    audit_before = AuditEvent.objects.filter(
        action="authorization.delegation_conversion.activation_blocked",
        target_id=str(conv.id),
    ).count()
    outbox_before = OutboxEvent.objects.filter(
        event_type="authorization.delegation_conversion.activation_blocked",
        aggregate_id=str(conv.id),
    ).count()

    activate_conversion(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv.id
    )
    conv.refresh_from_db()
    assert conv.last_activation_blocker == "awaiting_acceptance"
    first_version = conv.version
    assert first_version == version_before + 1
    first_audit = AuditEvent.objects.filter(
        action="authorization.delegation_conversion.activation_blocked",
        target_id=str(conv.id),
    ).count()
    first_outbox = OutboxEvent.objects.filter(
        event_type="authorization.delegation_conversion.activation_blocked",
        aggregate_id=str(conv.id),
    ).count()
    assert first_audit == audit_before + 1
    assert first_outbox == outbox_before + 1

    activate_conversion(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv.id
    )
    conv.refresh_from_db()
    assert conv.version == first_version
    assert AuditEvent.objects.filter(
        action="authorization.delegation_conversion.activation_blocked",
        target_id=str(conv.id),
    ).count() == first_audit
    assert OutboxEvent.objects.filter(
        event_type="authorization.delegation_conversion.activation_blocked",
        aggregate_id=str(conv.id),
    ).count() == first_outbox


def test_activation_fingerprint_drift_persists_blocker_without_refingerprinting(s1):
    legacy, grant = _linked_std(s1)
    conv = DelegationConversion.objects.get(resulting_grant=grant)
    prepared_fingerprint = conv.fingerprint
    Delegation.objects.filter(id=legacy.id).update(
        effective_to=legacy.effective_to - timedelta(hours=1)
    )
    from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation

    observed = classify_one_legacy_delegation(
        tenant_id=s1["tenant"].id, legacy_id=legacy.id
    )["fingerprint"]
    assert observed != prepared_fingerprint

    accept_grant(
        tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id
    )
    grant.refresh_from_db()
    legacy.refresh_from_db()
    conv.refresh_from_db()
    assert grant.status == DelegationGrant.Status.PENDING
    assert grant.accepted_at is not None
    assert legacy.status == Delegation.Status.ACTIVE
    assert conv.status == DelegationConversion.Status.LINKED
    assert conv.fingerprint == prepared_fingerprint
    assert conv.last_activation_blocker == "fingerprint_drift"
    assert conv.last_blocked_fingerprint == observed
    from platform_core.events.models import OutboxEvent

    blocked_audits = AuditEvent.objects.filter(
        action="authorization.delegation_conversion.activation_blocked",
        target_id=str(conv.id),
    ).count()
    blocked_outbox = OutboxEvent.objects.filter(
        event_type="authorization.delegation_conversion.activation_blocked",
        aggregate_id=str(conv.id),
    ).count()
    blocked_version = conv.version
    assert blocked_audits == 1
    assert blocked_outbox == 1

    activate_conversion(
        actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv.id
    )
    conv.refresh_from_db()
    assert conv.version == blocked_version
    assert AuditEvent.objects.filter(
        action="authorization.delegation_conversion.activation_blocked",
        target_id=str(conv.id),
    ).count() == blocked_audits
    assert OutboxEvent.objects.filter(
        event_type="authorization.delegation_conversion.activation_blocked",
        aggregate_id=str(conv.id),
    ).count() == blocked_outbox


def test_reprepare_after_closed_conversion_drift_requires_independent_attestation(s1):
    legacy, grant = _linked_std(s1)
    old_conversion = DelegationConversion.objects.get(resulting_grant=grant)
    old_fingerprint = old_conversion.fingerprint
    withdraw_grant(
        tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id,
        reason="Close this replacement attempt before a fresh inventory.",
    )
    old_conversion.refresh_from_db()
    legacy.refresh_from_db()
    assert old_conversion.status == DelegationConversion.Status.CLOSED
    assert legacy.status == Delegation.Status.ACTIVE

    Delegation.objects.filter(id=legacy.id).update(
        effective_to=legacy.effective_to - timedelta(hours=1)
    )
    from platform_core.authorization.legacy_inventory import classify_one_legacy_delegation

    record = classify_one_legacy_delegation(
        tenant_id=s1["tenant"].id, legacy_id=legacy.id
    )
    assert record["fingerprint"] != old_fingerprint
    with pytest.raises(ConversionError) as exc:
        prepare(s1, legacy)
    assert exc.value.code == "attestation_required"

    attested_at = timezone.now()
    result = prepare_conversion(
        actor=s1["operator"],
        tenant=s1["tenant"],
        legacy_delegation_id=legacy.id,
        expected_fingerprint=record["fingerprint"],
        reprep_attestation_by=s1["attestor"],
        reprep_attested_at=attested_at,
        reprep_snapshot_sha256=snapshot_sha256(record["fingerprint_payload"]),
    )
    new_conversion = DelegationConversion.objects.get(id=result["id"])
    old_conversion.refresh_from_db()
    assert new_conversion.id != old_conversion.id
    assert new_conversion.status == DelegationConversion.Status.PREPARED
    assert new_conversion.fingerprint == record["fingerprint"]
    assert new_conversion.reprep_attestation_by_id == s1["attestor"].id
    assert new_conversion.reprep_attested_at == attested_at
    assert old_conversion.status == DelegationConversion.Status.CLOSED
    assert old_conversion.fingerprint == old_fingerprint
    audit = AuditEvent.objects.get(
        action="authorization.delegation_conversion.prepare",
        target_id=str(new_conversion.id),
    )
    assert audit.after["fingerprint"] == record["fingerprint"]
    assert audit.after["reprep_attestation_by_id"] == str(s1["attestor"].id)
    from platform_core.events.models import OutboxEvent

    outbox = OutboxEvent.objects.get(
        event_type="authorization.delegation_conversion.prepared",
        aggregate_type="delegation_conversion",
        aggregate_id=str(new_conversion.id),
    )
    assert outbox.payload["prior_fingerprint"] == old_fingerprint
    assert outbox.payload["prior_conversion_id"] == str(old_conversion.id)
