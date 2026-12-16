"""D3.6a inventory hardening (SQLite functional evidence).

RLS behaviour under the restricted ``mova_app`` role is proven separately
in tests/security/test_d3_6a_inventory_rls.py; SQLite proves application
logic only (tenant iteration, classifications, blockers, fingerprints,
export hash, read-only guarantee).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_system_roles,
)
from platform_core.authorization.legacy_inventory import classify_legacy_delegations
from platform_core.authorization.models import (
    AccessScope,
    Delegation,
    DelegationGrant,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


def _make_tenant(slug, code):
    tenant = Tenant.objects.create(name=slug, slug=slug)
    org = Organization.objects.create(tenant=tenant, name=code, code=code)

    def make_user(tag):
        user = User.objects.create_user(email=f"{tag}@{slug}.local", password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm

    delegator, delegator_tm = make_user(f"{slug}-del")
    recipient, recipient_tm = make_user(f"{slug}-rcp")
    ensure_permission_catalogue()
    roles = ensure_system_roles(tenant)
    reader_role = Role.objects.create(tenant=tenant, code="d36a-reader", name="Reader")
    RolePermission.objects.create(
        tenant=tenant,
        role=reader_role,
        permission=Permission.objects.get(code="organization.site.read"),
    )
    reader_assignment = ensure_assignment(
        tenant, delegator_tm, reader_role, scope_type="tenant"
    )
    return {
        "tenant": tenant,
        "org": org,
        "delegator": delegator,
        "delegator_tm": delegator_tm,
        "recipient": recipient,
        "recipient_tm": recipient_tm,
        "roles": roles,
        "reader_assignment": reader_assignment,
    }


def _legacy(data, assignment, recipient_tm=None, **overrides):
    kwargs = {
        "tenant": data["tenant"],
        "from_assignment": assignment,
        "to_membership": recipient_tm or data["recipient_tm"],
        "created_by": data["delegator"],
    }
    kwargs.update(overrides)
    return Delegation.objects.create(**kwargs)


@pytest.fixture()
def inv(db):
    now = timezone.now()
    a = _make_tenant("d36a-a", "D36AA")
    b = _make_tenant("d36a-b", "D36AB")
    bounded = _legacy(
        a, a["reader_assignment"],
        effective_from=now - timedelta(days=1),
        effective_to=now + timedelta(days=29),
    )
    open_ended = _legacy(a, a["reader_assignment"])
    long_window = _legacy(
        a, a["reader_assignment"],
        effective_from=now - timedelta(days=1),
        effective_to=now + timedelta(days=100),
    )
    future = _legacy(
        a, a["reader_assignment"],
        effective_from=now + timedelta(days=1),
        effective_to=now + timedelta(days=31),
    )
    inactive_recipient = User.objects.create_user(
        email="d36a-inactive@d36a-a.local", password="test-pass"
    )
    inactive_tm = TenantMembership.objects.create(
        tenant=a["tenant"], user=inactive_recipient, role="member", is_active=False
    )
    inactive = _legacy(a, a["reader_assignment"], recipient_tm=inactive_tm)
    return {
        "now": now,
        "a": a,
        "b": b,
        "bounded": bounded,
        "open_ended": open_ended,
        "long_window": long_window,
        "future": future,
        "inactive": inactive,
    }


def _by_id(report):
    return {r["legacy_id"]: r for r in report["records"]}


@pytest.mark.django_db(transaction=True)
def test_multi_tenant_enumeration_and_zero_tenant(inv):
    report = classify_legacy_delegations(now=inv["now"])
    assert report["complete"] is True
    assert report["environment"]["database"]
    tenants = {t["tenant_id"]: t for t in report["tenants"]}
    # Tenant B has no legacy rows but was verifiably inspected.
    assert tenants[str(inv["b"]["tenant"].id)]["status"] == "ok"
    assert tenants[str(inv["b"]["tenant"].id)]["total"] == 0
    assert tenants[str(inv["a"]["tenant"].id)]["total"] == 5
    assert report["total"] == 5
    assert sum(report["counts"].values()) == 5
    assert all(
        r["tenant_id"] == str(inv["a"]["tenant"].id) for r in report["records"]
    )


@pytest.mark.django_db(transaction=True)
def test_tenant_restriction_and_no_cross_tenant_leak(inv):
    only_a = classify_legacy_delegations(
        now=inv["now"], tenant_ids=[inv["a"]["tenant"].id]
    )
    assert only_a["complete"] is True
    assert {t["tenant_id"] for t in only_a["tenants"]} == {str(inv["a"]["tenant"].id)}
    assert str(inv["b"]["tenant"].id) not in json.dumps(only_a)


@pytest.mark.django_db(transaction=True)
def test_inaccessible_tenant_is_incomplete_not_zero(inv):
    report = classify_legacy_delegations(
        now=inv["now"], tenant_ids=[uuid.uuid4(), inv["a"]["tenant"].id]
    )
    assert report["complete"] is False
    assert report["failures"]
    failed = [t for t in report["tenants"] if t["status"] == "failed"]
    assert len(failed) == 1
    # The accessible tenant still inventoried fully.
    assert report["total"] == 5


@pytest.mark.django_db(transaction=True)
def test_expiry_blockers_and_inactive_membership(inv):
    report = classify_legacy_delegations(now=inv["now"])
    by_id = _by_id(report)
    bounded = by_id[str(inv["bounded"].id)]
    assert bounded["classification"] == "valid"
    assert bounded["conversion_blockers"] == []
    assert bounded["fingerprint"]
    assert bounded["delegator_membership_id"] == str(inv["a"]["delegator_tm"].id)
    assert bounded["recipient_membership_id"] == str(inv["a"]["recipient_tm"].id)
    assert bounded["source_assignment_version"] is not None
    assert bounded["legacy_updated_at"]
    assert bounded["membership_evidence"]["recipient_tenant_membership_active"] is True

    open_ended = by_id[str(inv["open_ended"].id)]
    assert open_ended["classification"] == "valid"
    assert "open_ended_expiry" in open_ended["conversion_blockers"]
    assert "open_ended_expiry" in open_ended["reasons"]
    assert open_ended["expiry_evidence"]["open_ended"] is True

    long_window = by_id[str(inv["long_window"].id)]
    assert "window_exceeds_90_days" in long_window["conversion_blockers"]
    assert long_window["expiry_evidence"]["window_days"] > 90

    future = by_id[str(inv["future"].id)]
    assert "not_yet_effective" in future["conversion_blockers"]
    assert "not_yet_effective" in future["reasons"]

    inactive = by_id[str(inv["inactive"].id)]
    assert inactive["classification"] == "invalid_source"
    assert "recipient_tenant_membership_inactive" in inactive["reasons"]
    assert inactive["membership_evidence"]["recipient_tenant_membership_active"] is False
    assert "@" not in json.dumps(report)  # no emails / personal data


@pytest.mark.django_db(transaction=True)
def test_fingerprint_stability_sensitivity_and_repeatability(inv):
    first = classify_legacy_delegations(now=inv["now"])
    second = classify_legacy_delegations(now=inv["now"])
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    before = _by_id(first)[str(inv["bounded"].id)]["fingerprint"]
    inv["bounded"].effective_to = inv["now"] + timedelta(days=10)
    inv["bounded"].save(update_fields=["effective_to", "updated_at"])
    third = classify_legacy_delegations(now=inv["now"])
    after = _by_id(third)[str(inv["bounded"].id)]["fingerprint"]
    assert after != before


@pytest.mark.django_db(transaction=True)
def test_batched_large_population(inv):
    for _ in range(55):
        _legacy(
            inv["a"], inv["a"]["reader_assignment"],
            effective_from=inv["now"] - timedelta(days=1),
            effective_to=inv["now"] + timedelta(days=10),
        )
    report = classify_legacy_delegations(now=inv["now"], batch_size=7)
    assert report["complete"] is True
    assert report["total"] == 60
    assert sum(report["counts"].values()) == 60


@pytest.mark.django_db(transaction=True)
def test_read_only_guarantee(inv):
    legacy_before = list(
        Delegation.objects.values_list("id", "status", "updated_at", "effective_to")
    )
    grants_before = DelegationGrant.objects.count()
    classify_legacy_delegations(now=inv["now"])
    assert DelegationGrant.objects.count() == grants_before
    assert (
        list(Delegation.objects.values_list("id", "status", "updated_at", "effective_to"))
        == legacy_before
    )


@pytest.mark.django_db(transaction=True)
def test_command_export_sha256_and_incomplete_exit(inv, tmp_path):
    out = tmp_path / "inventory.json"
    stdout = StringIO()
    call_command(
        "inventory_legacy_delegations",
        tenant_ids=[str(inv["a"]["tenant"].id)],
        output=str(out),
        stdout=stdout,
    )
    text = out.read_text(encoding="utf-8")
    report = json.loads(text)
    assert report["complete"] is True
    assert report["total"] == 5
    digest = hashlib.sha256(text.rstrip("\n").encode("utf-8")).hexdigest()
    assert f"SHA-256: {digest}" in stdout.getvalue()

    out2 = tmp_path / "inventory-incomplete.json"
    with pytest.raises(CommandError):
        call_command(
            "inventory_legacy_delegations",
            tenant_ids=[str(uuid.uuid4())],
            output=str(out2),
            stdout=StringIO(),
        )
    incomplete = json.loads(out2.read_text(encoding="utf-8"))
    assert incomplete["complete"] is False
    assert incomplete["failures"]


@pytest.mark.django_db(transaction=True)
def test_cross_tenant_scope_org_delegation_not_silently_dropped(inv):
    """D1 (independent QA): a delegation whose source scope points at
    another tenant's organization matches no per-organization pass; it
    must surface as invalid_source, never vanish from a complete report."""
    a, b = inv["a"], inv["b"]
    cross_scope = AccessScope.objects.create(
        tenant=a["tenant"],
        organization=b["org"],
        scope_type=AccessScope.ScopeType.ORGANIZATION,
        label="cross-tenant-org",
    )
    cross_assignment = RoleAssignment.objects.create(
        tenant=a["tenant"],
        membership=a["delegator_tm"],
        role=Role.objects.get(tenant=a["tenant"], code="d36a-reader"),
        scope=cross_scope,
        status=RoleAssignment.Status.ACTIVE,
    )
    cross = _legacy(
        a, cross_assignment,
        effective_from=inv["now"] - timedelta(days=1),
        effective_to=inv["now"] + timedelta(days=29),
    )
    report = classify_legacy_delegations(now=inv["now"])
    assert report["complete"] is True
    record = _by_id(report)[str(cross.id)]
    assert record["classification"] == "invalid_source"
    assert "scope_organization_not_found" in record["reasons"]
    assert record["scope"]["organization_id"] == str(b["org"].id)


@pytest.mark.django_db(transaction=True)
def test_command_rejects_invalid_batch_size(inv):
    """D2 (independent QA): --batch-size 0 must be a clean CommandError,
    not an unhandled ValueError traceback."""
    with pytest.raises(CommandError, match="batch_size"):
        call_command(
            "inventory_legacy_delegations",
            tenant_ids=[str(inv["a"]["tenant"].id)],
            batch_size=0,
            stdout=StringIO(),
        )
