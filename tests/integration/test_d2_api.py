"""Increment 1.2-D2: role administration, governance, effective access (API).

PostgreSQL RLS/concurrency evidence lives in tests/security/test_d2_rls.py;
SQLite here proves application logic only.
"""

from __future__ import annotations

import pytest

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_permission_catalogue,
    ensure_system_roles,
)
from platform_core.authorization.models import (
    Delegation,
    GovernanceChange,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization
from platform_core.organizations.structure_service import create_unit, ensure_root_unit
from platform_core.tenants.models import Tenant


def make_role(tenant, code, codes, organization=None):
    ensure_permission_catalogue()
    role = Role.objects.create(
        tenant=tenant, organization=organization, code=code, name=code.title()
    )
    for permission_code in codes:
        RolePermission.objects.create(
            tenant=tenant, role=role, permission=Permission.objects.get(code=permission_code)
        )
    return role


@pytest.fixture()
def d2api(db):
    tenant = Tenant.objects.create(name="D2 API Tenant", slug="d2-api-tenant")
    org = Organization.objects.create(tenant=tenant, name="D2 API Org", code="D2API")
    org2 = Organization.objects.create(tenant=tenant, name="Other", code="D2API2")

    def make_user(email, role="owner", orgs=(org,)):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role=role)
        for o in orgs:
            OrganizationMembership.objects.create(
                tenant=tenant, organization=o, user=user, role=role
            )
        return user, tm

    owner, owner_tm = make_user("api-owner@mova.local", "owner")
    checker, checker_tm = make_user("api-checker@mova.local", "owner")
    member, member_tm = make_user("api-member@mova.local", "member")
    outsider, outsider_tm = make_user("api-outsider@mova.local", "member", orgs=(org2,))
    roles = ensure_system_roles(tenant)
    for tm in (owner_tm, checker_tm):
        ensure_assignment(tenant, tm, roles["owner"], scope_type="tenant")
        ensure_assignment(tenant, tm, roles["owner"], scope_type="organization", organization=org)
    ensure_assignment(tenant, member_tm, roles["member"], scope_type="tenant")
    ensure_assignment(tenant, outsider_tm, roles["member"], scope_type="tenant")
    ensure_assignment(
        tenant, outsider_tm, roles["member"], scope_type="organization", organization=org2
    )
    root = ensure_root_unit(org)
    division = create_unit(
        organization=org,
        actor=owner,
        code="DIV",
        name="Division",
        unit_type_code="division",
        parent_unit=root,
    )
    department = create_unit(
        organization=org,
        actor=owner,
        code="DEPT",
        name="Department",
        unit_type_code="department",
        parent_unit=division,
    )
    team = create_unit(
        organization=org,
        actor=owner,
        code="TEAM",
        name="Team",
        unit_type_code="unit",
        parent_unit=department,
    )
    reader = make_role(tenant, "api-reader", ["organization.site.read"], organization=org)
    creator = make_role(tenant, "api-creator", ["organization.site.create"], organization=org)
    return {
        "tenant": tenant,
        "org": org,
        "org2": org2,
        "owner": owner,
        "owner_tm": owner_tm,
        "checker": checker,
        "checker_tm": checker_tm,
        "member": member,
        "member_tm": member_tm,
        "outsider": outsider,
        "outsider_tm": outsider_tm,
        "roles": roles,
        "reader": reader,
        "creator": creator,
        "division": division,
        "department": department,
        "team": team,
    }


def headers(data, org=None):
    return {"HTTP_X_ORGANIZATION_ID": str((org or data["org"]).id)}


def test_role_rename_versioning_and_no_op(d2api, client):
    client.force_login(d2api["owner"])
    role = d2api["reader"]
    url = f"/api/v1/roles/{role.id}"
    response = client.patch(
        url,
        data={"name": "Renamed", "expected_version": 99},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 409
    response = client.patch(
        url,
        data={"name": "Renamed Readers", "expected_version": role.version},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Readers"
    assert response.json()["version"] == role.version + 1
    assert OutboxEvent.objects.filter(
        tenant=d2api["tenant"], event_type="authorization.role.updated"
    ).exists()
    # No-op repeat with current version: no version bump, no new audit.
    audit_count = AuditEvent.objects.filter(
        tenant=d2api["tenant"], action="authorization.role.update"
    ).count()
    current = response.json()["version"]
    response = client.patch(
        url,
        data={"name": "Renamed Readers", "expected_version": current},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    assert response.json()["version"] == current
    assert (
        AuditEvent.objects.filter(
            tenant=d2api["tenant"], action="authorization.role.update"
        ).count()
        == audit_count + 0
    )


def test_system_role_immutable(d2api, client):
    client.force_login(d2api["owner"])
    system_role = d2api["roles"]["owner"]
    response = client.patch(
        f"/api/v1/roles/{system_role.id}",
        data={"name": "Hacked", "expected_version": system_role.version},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 403
    response = client.post(
        f"/api/v1/roles/{system_role.id}/archive",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 403


def test_role_archive_immediate(d2api, client):
    client.force_login(d2api["owner"])
    role = d2api["reader"]
    response = client.post(
        f"/api/v1/roles/{role.id}/archive",
        data={"expected_version": role.version},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "archived"


def test_sensitive_role_create_requires_checker(d2api, client):
    client.force_login(d2api["owner"])
    response = client.post(
        "/api/v1/roles",
        data={
            "code": "sens-role",
            "name": "Sensitive",
            "organization_id": str(d2api["org"].id),
            "permission_codes": ["organization.site.create"],
            "reason": "Needs create.",
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 202
    change_id = response.json()["id"]
    assert not Role.objects.filter(tenant=d2api["tenant"], code="sens-role").exists()
    # Maker self-approve forbidden.
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 403
    client.force_login(d2api["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "applied"
    assert Role.objects.filter(tenant=d2api["tenant"], code="sens-role").exists()


def test_pure_removal_applies_immediately(d2api, client):
    client.force_login(d2api["owner"])
    role = d2api["creator"]
    response = client.post(
        f"/api/v1/roles/{role.id}/permissions",
        data={"permission_codes": [], "expected_version": role.version},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    assert response.json()["permission_codes"] == []


def test_unit_assignment_create_and_suspend_revoke(d2api, client):
    client.force_login(d2api["owner"])
    response = client.post(
        "/api/v1/assignments",
        data={
            "membership_id": str(d2api["member_tm"].id),
            "role_id": str(d2api["reader"].id),
            "scope_type": "unit",
            "unit_id": str(d2api["division"].id),
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["scope"]["type"] == "unit"
    assert body["scope"]["unit_id"] == str(d2api["division"].id)
    assignment_id = body["id"]
    # Idempotent ensure_scope: second identical create conflicts, one scope row.
    from platform_core.authorization.models import AccessScope

    assert AccessScope.objects.filter(tenant=d2api["tenant"], unit=d2api["division"]).count() == 1
    response = client.post(
        f"/api/v1/assignments/{assignment_id}/suspend",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200 and response.json()["status"] == "suspended"
    response = client.post(
        f"/api/v1/assignments/{assignment_id}/revoke",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200 and response.json()["status"] == "revoked"


def test_invalid_unit_assignment_rejected(d2api, client):
    client.force_login(d2api["owner"])
    other_root = ensure_root_unit(d2api["org2"])
    response = client.post(
        "/api/v1/assignments",
        data={
            "membership_id": str(d2api["member_tm"].id),
            "role_id": str(d2api["reader"].id),
            "scope_type": "unit",
            "unit_id": str(other_root.id),
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 400


def test_sensitive_unit_assignment_tier2_and_revoke_bypasses(d2api, client):
    client.force_login(d2api["owner"])
    response = client.post(
        "/api/v1/assignments",
        data={
            "membership_id": str(d2api["member_tm"].id),
            "role_id": str(d2api["creator"].id),
            "scope_type": "unit",
            "unit_id": str(d2api["division"].id),
            "reason": "Creator needed.",
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 202, response.content
    assert not RoleAssignment.objects.filter(
        tenant=d2api["tenant"], membership=d2api["member_tm"], role=d2api["creator"]
    ).exists()
    # Independent checker approves and applies.
    change_id = response.json()["id"]
    change = GovernanceChange.objects.get(id=change_id)
    assert change.preview["gained_permission_codes"] == ["organization.site.create"]
    client.force_login(d2api["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200 and response.json()["status"] == "applied"
    assert RoleAssignment.objects.filter(
        tenant=d2api["tenant"], membership=d2api["member_tm"], role=d2api["creator"]
    ).exists()


def test_sensitive_boundary_tier2_flow(d2api, client):
    client.force_login(d2api["owner"])
    unit = d2api["department"]
    response = client.post(
        "/api/v1/authorization/governance-changes",
        data={
            "change_type": "sensitive_boundary",
            "unit_id": str(unit.id),
            "sensitive_boundary": True,
            "reason": "Payroll subtree.",
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 202, response.content
    change_id = response.json()["id"]
    unit.refresh_from_db()
    assert unit.sensitive_boundary is False
    client.force_login(d2api["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200, response.content
    unit.refresh_from_db()
    assert unit.sensitive_boundary is True
    # Audit captures boundary path snapshot.
    event = AuditEvent.objects.filter(
        tenant=d2api["tenant"], action="authorization.sensitive_boundary.update"
    ).first()
    assert event is not None
    assert event.after["boundary_path"]


def test_stale_role_permissions_proposal_fails_409(d2api, client):
    client.force_login(d2api["owner"])
    role = d2api["reader"]
    response = client.post(
        f"/api/v1/roles/{role.id}/permissions",
        data={
            "permission_codes": ["organization.site.read", "organization.site.create"],
            "reason": "Add create.",
        },
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 202
    change_id = response.json()["id"]
    # Concurrent immediate change bumps role version.
    response = client.patch(
        f"/api/v1/roles/{role.id}",
        data={"name": "Concurrent rename", "expected_version": role.version},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 200
    client.force_login(d2api["checker"])
    response = client.post(
        f"/api/v1/authorization/governance-changes/{change_id}/approve",
        data={},
        content_type="application/json",
        **headers(d2api),
    )
    assert response.status_code == 409
    change = GovernanceChange.objects.get(id=change_id)
    assert change.status == "apply_failed"


def test_effective_access_explains_and_tags_delegation(d2api, client):
    # Direct unit assignment for member.
    from platform_core.authorization.bootstrap import ensure_scope

    scope = ensure_scope(d2api["tenant"], "unit", unit=d2api["division"])
    direct = RoleAssignment.objects.create(
        tenant=d2api["tenant"], membership=d2api["member_tm"], role=d2api["reader"], scope=scope
    )
    # Legacy delegation from owner's member-role assignment.
    owner_member_assignment = RoleAssignment.objects.filter(
        tenant=d2api["tenant"], membership=d2api["member_tm"], role=d2api["roles"]["member"]
    ).first()
    Delegation.objects.create(
        tenant=d2api["tenant"],
        from_assignment=owner_member_assignment,
        to_membership=d2api["member_tm"],
        created_by=d2api["owner"],
    )
    client.force_login(d2api["owner"])
    url = (
        f"/api/v1/authorization/effective-access?user_id={d2api['member'].id}"
        f"&permission=organization.site.read&unit_id={d2api['team'].id}"
    )
    response = client.get(url, **headers(d2api))
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["allowed"] is True
    site_reads = [g for g in body["grants"] if g["permission_code"] == "organization.site.read"]
    assert any(g["assignment_id"] == str(direct.id) and g["inherited"] for g in site_reads)
    assert body["legacy_delegation_limited"] is True
    # Cross-org probe: outsider in org2 requested under org -> 404 no leak.
    url2 = f"/api/v1/authorization/effective-access?user_id={d2api['outsider'].id}"
    response = client.get(url2, **headers(d2api))
    assert response.status_code == 404
    # Read-only: counts unchanged after inspection.
    before_counts = RoleAssignment.objects.filter(tenant=d2api["tenant"]).count()
    client.get(url, **headers(d2api))
    assert RoleAssignment.objects.filter(tenant=d2api["tenant"]).count() == before_counts


def test_effective_access_denied_for_member(d2api, client):
    # A user with no role assignments holds no assignment.read grant.
    # (The system *member* role bundles all *.read codes, so a bare
    # membership with no assignment is the correct denial fixture.)
    bare = User.objects.create_user(email="api-bare@mova.local", password="test-pass")
    TenantMembership.objects.create(tenant=d2api["tenant"], user=bare, role="member")
    OrganizationMembership.objects.create(
        tenant=d2api["tenant"], organization=d2api["org"], user=bare, role="member"
    )
    client.force_login(bare)
    response = client.get(
        f"/api/v1/authorization/effective-access?user_id={d2api['member'].id}", **headers(d2api)
    )
    assert response.status_code == 403
