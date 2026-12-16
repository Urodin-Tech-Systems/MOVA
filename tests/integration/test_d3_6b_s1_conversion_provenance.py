"""D3.6b S1: DelegationConversion provenance, preparation and linkage.

SQLite proves application/service logic (labelled functional evidence
only); PostgreSQL FORCE RLS and concurrency evidence live in
tests/security/test_d3_6b_s1_conversion_rls.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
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
    link_grant,
    prepare_conversion,
    snapshot_sha256,
)
from platform_core.authorization.delegation_service import (
    _activation_blocker,
    _permission_codes,
    accept_grant,
    create_grant,
    reactivate_grant,
    refresh_grant,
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


def test_link_rejects_already_active_grant(s1):
    legacy = s1["legacy"](s1["std_assignment"])
    conv = prepare(s1, legacy)
    grant, _ = create_pending_grant(s1, s1["std_assignment"], STD_CODES)
    accept_grant(tenant=s1["tenant"], actor=s1["recipient"], grant_id=grant.id)
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.ACTIVE
    with pytest.raises(ConversionError) as exc:
        link_grant(
            actor=s1["operator"], tenant=s1["tenant"], conversion_id=conv["id"], grant_id=grant.id
        )
    assert exc.value.code == "manual_disposition_required"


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
    assert grant.status == DelegationGrant.Status.PENDING
    assert grant.accepted_at is not None  # acceptance recorded, activation held
    assert _activation_blocker(grant, _permission_codes(grant), timezone.now()) == (
        "awaiting_conversion_activation"
    )
    # Even with legacy authority removed, held grant grants nothing.
    Delegation.objects.filter(id=legacy.id).update(status=Delegation.Status.REVOKED)
    refreshed = refresh_grant(grant)
    assert refreshed.status == DelegationGrant.Status.PENDING


def test_hold_blocks_accept_api_path(s1, client):
    legacy, grant = _linked_std(s1)
    response = post(client, s1["recipient"], f"{BASE}/{grant.id}/accept", org=s1["org"])
    assert response.status_code == 200, response.content
    grant.refresh_from_db()
    assert grant.status == DelegationGrant.Status.PENDING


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
    assert grant.status == DelegationGrant.Status.PENDING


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
