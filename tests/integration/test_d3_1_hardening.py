"""Increment 1.2-D3.1: delegation cannot confer governance authority;
governance/role concurrency state machine (API level).

PostgreSQL genuine-concurrency evidence lives in
tests/security/test_d3_1_concurrency.py. SQLite here proves logic only.
"""

from __future__ import annotations

import pytest

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.authorization.models import (
    Delegation,
    GovernanceChange,
    Role,
)
from platform_core.authorization.services import grantable_permission_codes
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant


@pytest.fixture()
def d31(db):
    tenant = Tenant.objects.create(name="D3.1 Tenant", slug="d31-tenant")
    org = Organization.objects.create(tenant=tenant, name="D3.1 Org", code="D31")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="owner")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="owner"
        )
        return user, tm

    owner, owner_tm = make_user("d31-owner@mova.local")
    checker, checker_tm = make_user("d31-checker@mova.local")
    member, member_tm = make_user("d31-member@mova.local")
    roles = ensure_system_roles(tenant)
    owner_assignment = ensure_assignment(tenant, owner_tm, roles["owner"], scope_type="tenant")
    ensure_assignment(tenant, checker_tm, roles["owner"], scope_type="tenant")
    ensure_assignment(tenant, member_tm, roles["member"], scope_type="tenant")
    # Legacy delegation: member receives owner's whole (tenant-scope) bundle.
    Delegation.objects.create(
        tenant=tenant, from_assignment=owner_assignment, to_membership=member_tm,
        created_by=owner,
    )
    role = Role.objects.create(
        tenant=tenant, organization=org, code="d31-plain", name="Plain"
    )
    return {
        "tenant": tenant, "org": org, "owner": owner, "owner_tm": owner_tm,
        "checker": checker, "checker_tm": checker_tm, "member": member,
        "member_tm": member_tm, "roles": roles, "role": role,
    }


def headers(data):
    return {"HTTP_X_ORGANIZATION_ID": str(data["org"].id)}


def propose_sensitive_role(data, client, code="d31-sens", **extra):
    client.force_login(data["owner"])
    payload = {
        "code": code, "name": "Sensitive", "organization_id": str(data["org"].id),
        "permission_codes": ["organization.site.create"], "reason": "Needs create.",
    }
    payload.update(extra)
    return client.post(
        "/api/v1/roles", data=payload, content_type="application/json", **headers(data)
    )


def approve(data, client, change_id, user):
    client.force_login(user)
    return client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={}, content_type="application/json", **headers(data),
    )


def test_delegated_user_cannot_be_checker(d31, client):
    response = propose_sensitive_role(d31, client)
    assert response.status_code == 202, response.content
    change_id = response.json()["id"]
    # The member holds authorization.role.manage ONLY via legacy delegation.
    response = approve(d31, client, change_id, d31["member"])
    assert response.status_code == 403
    assert GovernanceChange.objects.get(id=change_id).status == "pending"
    # Directly authorised checker still works.
    response = approve(d31, client, change_id, d31["checker"])
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "applied"


def test_delegated_user_cannot_perform_role_management(d31, client):
    client.force_login(d31["member"])
    response = client.post(
        "/api/v1/roles",
        data={
            "code": "d31-delegated", "name": "Nope",
            "organization_id": str(d31["org"].id),
            "permission_codes": ["organization.site.read"], "reason": "x",
        },
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 403
    role = d31["role"]
    response = client.patch(
        f"/api/v1/roles/{role.id}",
        data={"name": "Delegated rename", "expected_version": role.version},
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 403
    response = client.post(
        f"/api/v1/assignments/{role.id}/revoke",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code in (403, 404)
    assert Role.objects.get(id=role.id).name == "Plain"


def test_grantable_excludes_delegation_but_includes_direct(d31):
    member_codes = grantable_permission_codes(
        user=d31["member"], tenant=d31["tenant"], membership=d31["member_tm"]
    )
    assert "authorization.role.manage" not in member_codes
    assert "organization.site.read" in member_codes  # direct member role
    checker_codes = grantable_permission_codes(
        user=d31["checker"], tenant=d31["tenant"], membership=d31["checker_tm"]
    )
    assert "authorization.role.manage" in checker_codes


def test_double_approve_rejected_and_applied_not_overwritten(d31, client):
    change_id = propose_sensitive_role(d31, client).json()["id"]
    response = approve(d31, client, change_id, d31["checker"])
    assert response.status_code == 200 and response.json()["status"] == "applied"
    response = approve(d31, client, change_id, d31["checker"])
    assert response.status_code == 409
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/apply",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409
    change = GovernanceChange.objects.get(id=change_id)
    assert change.status == "applied"
    # Exactly one apply audit + outbox despite duplicate submissions.
    assert AuditEvent.objects.filter(
        tenant=d31["tenant"], action="authorization.governance.apply"
    ).count() == 1
    assert OutboxEvent.objects.filter(
        tenant=d31["tenant"], event_type="authorization.governance.applied"
    ).count() == 1
    assert Role.objects.filter(tenant=d31["tenant"], code="d31-sens").count() == 1


def test_reject_then_approve_and_approve_then_reject_rejected(d31, client):
    change_id = propose_sensitive_role(d31, client, code="d31-rej").json()["id"]
    client.force_login(d31["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/reject",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    assert approve(d31, client, change_id, d31["checker"]).status_code == 409
    assert GovernanceChange.objects.get(id=change_id).status == "rejected"

    change_id = propose_sensitive_role(d31, client, code="d31-app").json()["id"]
    assert approve(d31, client, change_id, d31["checker"]).status_code == 200
    client.force_login(d31["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/reject",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409
    assert GovernanceChange.objects.get(id=change_id).status == "applied"


def test_future_effective_approve_once_then_apply_once(d31, client):
    from datetime import timedelta

    from django.utils import timezone

    response = propose_sensitive_role(
        d31, client, code="d31-future",
        effective_at=(timezone.now() + timedelta(days=1)).isoformat(),
    )
    assert response.status_code == 202, response.content
    change_id = response.json()["id"]
    response = approve(d31, client, change_id, d31["checker"])
    assert response.status_code == 200 and response.json()["status"] == "approved"
    # Re-approval of a decided change is rejected, not silently re-applied.
    assert approve(d31, client, change_id, d31["checker"]).status_code == 409
    client.force_login(d31["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/apply",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409  # not yet effective
    change = GovernanceChange.objects.get(id=change_id)
    change.effective_at = timezone.now() - timedelta(minutes=1)
    change.save(update_fields=["effective_at"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/apply",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 200 and response.json()["status"] == "applied"
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/apply",
        data={}, content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409
    assert GovernanceChange.objects.get(id=change_id).status == "applied"


def test_maker_cancel_only_pending_once(d31, client):
    change_id = propose_sensitive_role(d31, client, code="d31-cancel").json()["id"]
    client.force_login(d31["owner"])
    url = f"/api/v1/authorization/governance-changes/{change_id}/cancel"
    response = client.post(url, data={}, content_type="application/json", **headers(d31))
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    response = client.post(url, data={}, content_type="application/json", **headers(d31))
    assert response.status_code == 409
    assert approve(d31, client, change_id, d31["checker"]).status_code == 409


def test_role_rename_and_archive_stale_versions(d31, client):
    client.force_login(d31["owner"])
    role = d31["role"]
    response = client.patch(
        f"/api/v1/roles/{role.id}",
        data={"name": "Stale", "expected_version": role.version + 5},
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409
    response = client.patch(
        f"/api/v1/roles/{role.id}",
        data={"name": "Renamed", "expected_version": role.version},
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 200 and response.json()["version"] == role.version + 1
    response = client.post(
        f"/api/v1/roles/{role.id}/archive",
        data={"expected_version": role.version},
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 409  # version moved by rename
    response = client.post(
        f"/api/v1/roles/{role.id}/archive",
        data={"expected_version": role.version + 1},
        content_type="application/json", **headers(d31),
    )
    assert response.status_code == 200 and response.json()["status"] == "archived"
    # Existing audit behaviour preserved.
    assert AuditEvent.objects.filter(
        tenant=d31["tenant"], action="authorization.role.archive"
    ).exists()
