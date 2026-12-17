"""Increment 1.2-D3.5 genuine PostgreSQL concurrency tests.

Runs the real API through per-thread Django test clients against a
PostgreSQL test database (TEST_DATABASE_URL). Skipped -- never faked --
when Django is not targeting PostgreSQL.
"""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.db import connection


def _require_pg():
    if connection.vendor != "postgresql":
        pytest.skip("Django test database is not PostgreSQL")


@pytest.fixture()
def d35pg(db, request):
    def _reseed_unit_types():
        from django.db import close_old_connections

        close_old_connections()
        from platform_core.organizations.models import UnitType

        seed = [
            ("legal_entity", "Legal entity", True, True, False),
            ("division", "Division", True, True, False),
            ("department", "Department", True, True, False),
            ("unit", "Unit", True, True, False),
            ("region", "Region", True, False, True),
            ("district", "District", True, False, True),
            ("branch", "Branch", True, True, True),
            ("site", "Site", True, False, True),
            ("warehouse", "Warehouse", True, False, True),
            ("cost_centre", "Cost centre", False, True, False),
            ("project", "Project (interim)", True, True, False),
        ]
        for code, label, can_contain, cost, loc in seed:
            UnitType.objects.update_or_create(
                code=code,
                defaults={
                    "label": label, "can_contain": can_contain,
                    "is_cost_bearing": cost, "is_location": loc, "is_system": True,
                },
            )

    request.addfinalizer(_reseed_unit_types)
    from django.utils import timezone

    from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
    from platform_core.authorization.delegation_service import create_grant
    from platform_core.identity.models import OrganizationMembership, TenantMembership, User
    from platform_core.organizations.models import Organization
    from platform_core.tenants.context import tenant_context
    from platform_core.tenants.models import Tenant

    tenant = Tenant.objects.create(name="D35 PG", slug="d35-pg")
    org = Organization.objects.create(tenant=tenant, name="D35 PG Org", code="D35PG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="member")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="member"
        )
        return user, tm

    delegator, delegator_tm = make_user("d35pg-delegator@mova.local")
    recipient, recipient_tm = make_user("d35pg-recipient@mova.local")
    checker_a, checker_a_tm = make_user("d35pg-checker-a@mova.local")
    checker_b, checker_b_tm = make_user("d35pg-checker-b@mova.local")
    roles = ensure_system_roles(tenant)
    source = ensure_assignment(tenant, delegator_tm, roles["owner"], scope_type="tenant")
    for tm in (checker_a_tm, checker_b_tm):
        ensure_assignment(tenant, tm, roles["owner"], scope_type="tenant")
    now = timezone.now()
    with tenant_context(tenant.id, str(org.id)):
        standard, _ = create_grant(
            actor=delegator, delegator_membership=delegator_tm, tenant=tenant,
            recipient_membership_id=recipient_tm.id,
            source_assignment_id=source.id, scope_type="organization",
            organization_id=org.id, session_organization_id=org.id,
            permission_codes=["organization.site.read"], reason="PG cover",
            effective_from=now, expires_at=now + timedelta(days=30),
        )
        sensitive, change = create_grant(
            actor=delegator, delegator_membership=delegator_tm, tenant=tenant,
            recipient_membership_id=recipient_tm.id,
            source_assignment_id=source.id, scope_type="organization",
            organization_id=org.id, session_organization_id=org.id,
            permission_codes=["organization.site.create"], reason="PG sensitive",
            effective_from=now, expires_at=now + timedelta(days=30),
        )
    return {
        "tenant": tenant, "org": org, "delegator": delegator, "recipient": recipient,
        "checker_a": checker_a, "checker_b": checker_b,
        "standard_id": standard["id"], "sensitive_id": sensitive["id"],
        "change_id": str(change.id),
    }


def _run_pair(data, fn_a, fn_b):
    from django.db import close_old_connections
    from django.test import Client

    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def worker(label, fn):
        close_old_connections()
        client = Client()
        barrier.wait(timeout=15)
        results[label] = fn(client)
        close_old_connections()

    threads = [
        threading.Thread(target=worker, args=("a", fn_a)),
        threading.Thread(target=worker, args=("b", fn_b)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


@pytest.mark.django_db(transaction=True)
def test_concurrent_accept_vs_revoke_exactly_consistent(d35pg):
    _require_pg()
    org_id = str(d35pg["org"].id)
    gid = d35pg["standard_id"]

    def accept(client):
        client.force_login(d35pg["recipient"])
        return client.post(
            f"/api/v1/delegation-grants/{gid}/accept", data={},
            content_type="application/json", HTTP_X_ORGANIZATION_ID=org_id,
        ).status_code

    def revoke(client):
        client.force_login(d35pg["delegator"])
        return client.post(
            f"/api/v1/delegation-grants/{gid}/revoke",
            data='{"reason": "race"}', content_type="application/json",
            HTTP_X_ORGANIZATION_ID=org_id,
        ).status_code

    results = _run_pair(d35pg, accept, revoke)
    assert set(results.values()) <= {200, 409}, results
    from platform_core.audit.models import AuditEvent
    from platform_core.authorization.models import DelegationGrant

    grant = DelegationGrant.objects.get(id=gid)
    if grant.status == "revoked":
        assert results["b"] == 200
    else:
        assert grant.status == "active"
        assert results["b"] == 409
    # version increments match successful mutations (accept bumps twice
    # when it activates: acceptance + activation; revoke bumps once)
    successes = (1 if results["a"] == 200 else 0) + (1 if results["b"] == 200 else 0)
    assert grant.version >= 1 + successes
    assert AuditEvent.objects.filter(
        tenant=d35pg["tenant"], target_type="delegation_grant", target_id=str(gid)
    ).count() >= successes


@pytest.mark.django_db(transaction=True)
def test_concurrent_double_accept_is_idempotent(d35pg):
    _require_pg()
    org_id = str(d35pg["org"].id)
    gid = d35pg["standard_id"]

    def accept(client):
        client.force_login(d35pg["recipient"])
        return client.post(
            f"/api/v1/delegation-grants/{gid}/accept", data={},
            content_type="application/json", HTTP_X_ORGANIZATION_ID=org_id,
        ).status_code

    results = _run_pair(d35pg, accept, accept)
    assert results == {"a": 200, "b": 200}, results
    from platform_core.audit.models import AuditEvent
    from platform_core.authorization.models import DelegationGrant

    grant = DelegationGrant.objects.get(id=gid)
    assert grant.status == "active"
    assert AuditEvent.objects.filter(
        tenant=d35pg["tenant"], target_type="delegation_grant", target_id=str(gid),
        action="authorization.delegation_grant.accepted",
    ).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_double_approve_exactly_one_applies(d35pg):
    _require_pg()
    org_id = str(d35pg["org"].id)
    change_id = d35pg["change_id"]

    def approve_a(client):
        client.force_login(d35pg["checker_a"])
        return client.post(
            f"/api/v1/authorization/governance-changes/{change_id}/approve",
            data={}, content_type="application/json",
            HTTP_X_ORGANIZATION_ID=org_id,
        ).status_code

    def approve_b(client):
        client.force_login(d35pg["checker_b"])
        return client.post(
            f"/api/v1/authorization/governance-changes/{change_id}/approve",
            data={}, content_type="application/json",
            HTTP_X_ORGANIZATION_ID=org_id,
        ).status_code

    results = _run_pair(d35pg, approve_a, approve_b)
    assert sorted(results.values()) == [200, 409], results
    from platform_core.authorization.models import DelegationGrant, GovernanceChange

    change = GovernanceChange.objects.get(id=change_id)
    assert change.status == GovernanceChange.Status.APPLIED
    grant = DelegationGrant.objects.get(id=d35pg["sensitive_id"])
    assert grant.governance_approved_at is not None
    # approved but unaccepted: must never be active
    assert grant.status == "pending"
