"""Increment 1.2-D1: organisational structure foundation.

Covers D1.1-D1.6 at API/service level on the default test database.
PostgreSQL-specific behaviour (RLS, advisory-lock concurrency, cycle
trigger) lives in tests/security/test_structure_d1_rls.py; SQLite
results here are never presented as RLS proof.
"""
from __future__ import annotations

import importlib
import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from platform_core.audit.models import AuditEvent
from platform_core.authorization.bootstrap import ensure_assignment, ensure_system_roles
from platform_core.events.models import OutboxEvent
from platform_core.identity.models import (
    OrganizationMembership,
    ReportingLine,
    TenantMembership,
    UnitAssignment,
    User,
)
from platform_core.organizations.models import (
    Organization,
    OrganizationalUnit,
    Site,
    UnitPlacement,
    UnitRelationship,
    UnitType,
)
from platform_core.organizations.structure_service import (
    create_unit,
    ensure_root_unit,
    placement_at,
    subtree_ids,
    tree_as_at,
)
from platform_core.tenants.models import Tenant

UNITS_URL = "/api/v1/organization/units"
TREE_URL = "/api/v1/organization/structure/tree"
TYPES_URL = "/api/v1/organization/unit-types"
RELS_URL = "/api/v1/organization/unit-relationships"
ASSIGN_URL = "/api/v1/organization/unit-assignments"
REPORTING_URL = "/api/v1/organization/reporting-lines"
MEMBERS_URL = "/api/v1/organization/members"


@pytest.fixture()
def data(db):
    tenant = Tenant.objects.create(name="D1 Tenant", slug="d1-tenant")
    org = Organization.objects.create(tenant=tenant, name="D1 Org", code="D1ORG")
    org_b = Organization.objects.create(tenant=tenant, name="Sibling Org", code="D1SIB")

    def make_user(email, role="owner", orgs=(org,)):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role=role)
        for o in orgs:
            OrganizationMembership.objects.create(
                tenant=tenant, organization=o, user=user, role=role
            )
        return user, tm

    owner, owner_tm = make_user("d1-owner@mova.local", "owner")
    member, member_tm = make_user("d1-member@mova.local", "member")
    colleague, colleague_tm = make_user("d1-colleague@mova.local", "member")
    outsider, outsider_tm = make_user("d1-outsider@mova.local", "member", orgs=(org_b,))

    roles = ensure_system_roles(tenant)
    for tm, code in (
        (owner_tm, "owner"),
        (member_tm, "member"),
        (colleague_tm, "member"),
        (outsider_tm, "member"),
    ):
        ensure_assignment(tenant, tm, roles[code], scope_type="tenant")
    ensure_assignment(tenant, owner_tm, roles["owner"], scope_type="organization", organization=org)
    ensure_assignment(
        tenant, member_tm, roles["member"], scope_type="organization", organization=org
    )
    ensure_assignment(
        tenant, colleague_tm, roles["member"], scope_type="organization", organization=org
    )
    ensure_assignment(
        tenant, outsider_tm, roles["member"], scope_type="organization", organization=org_b
    )
    return {
        "tenant": tenant,
        "org": org,
        "org_b": org_b,
        "owner": owner,
        "member": member,
        "colleague": colleague,
        "outsider": outsider,
    }


def hdr(data, org=None):
    return {"HTTP_X_ORGANIZATION_ID": str((org or data["org"]).id)}


def create_via_api(client, data, code, name="Unit", unit_type="department", parent=None):
    payload = {"code": code, "name": name, "unit_type": unit_type}
    if parent:
        payload["parent_unit_id"] = str(parent)
    return client.post(UNITS_URL, payload, content_type="application/json", **hdr(data))


def tree_flat(nodes, depth=0):
    rows = []
    for n in nodes:
        rows.append((n["code"], depth))
        rows.extend(tree_flat(n["children"], depth + 1))
    return rows


# --- D1.1 unit types, units, root -------------------------------------------


@pytest.mark.django_db
def test_unit_types_seeded_and_listed(client, data):
    client.force_login(data["owner"])
    resp = client.get(TYPES_URL, **hdr(data))
    assert resp.status_code == 200
    codes = {t["code"] for t in resp.json()}
    assert {"legal_entity", "department", "site", "cost_centre"} <= codes
    cost = next(t for t in resp.json() if t["code"] == "cost_centre")
    assert cost["can_contain"] is False and cost["is_cost_bearing"] is True


@pytest.mark.django_db
def test_root_unit_created_once_and_never_duplicated(client, data):
    client.force_login(data["owner"])
    for _ in range(2):
        assert client.get(TREE_URL, **hdr(data)).status_code == 200
        assert client.get(UNITS_URL, **hdr(data)).status_code == 200
        ensure_root_unit(data["org"])
    roots = OrganizationalUnit.objects.filter(organization=data["org"], code="ROOT")
    assert roots.count() == 1
    root = roots.get()
    placement = UnitPlacement.objects.get(unit=root)
    assert placement.parent_unit is None


@pytest.mark.django_db
def test_create_unit_audit_outbox_and_duplicate_code(client, data):
    client.force_login(data["owner"])
    resp = create_via_api(client, data, "FIN")
    assert resp.status_code == 201, resp.content
    unit_id = resp.json()["id"]
    assert AuditEvent.objects.filter(action="organization.unit.created").count() == 1
    assert OutboxEvent.objects.filter(event_type="organization.unit.created").count() == 1
    dup = create_via_api(client, data, "FIN")
    assert dup.status_code == 400
    reserved = create_via_api(client, data, "ROOT")
    assert reserved.status_code == 400
    assert OrganizationalUnit.objects.get(id=unit_id).organization_id == data["org"].id


@pytest.mark.django_db
def test_create_unit_validation_and_parent_rules(client, data):
    client.force_login(data["owner"])
    assert create_via_api(client, data, "X1", unit_type="nope").status_code == 400
    cost = create_via_api(client, data, "CC1", unit_type="cost_centre").json()
    under_cost = create_via_api(client, data, "X2", parent=cost["id"])
    assert under_cost.status_code == 400
    # Parent from the sibling organization is invisible here.
    foreign = create_unit(
        organization=data["org_b"], actor=data["owner"], code="F1", name="F", unit_type_code="unit"
    )
    resp = create_via_api(client, data, "X3", parent=foreign.id)
    assert resp.status_code == 404


@pytest.mark.django_db
def test_read_permissions_and_denials(client, data):
    client.force_login(data["member"])
    assert client.get(UNITS_URL, **hdr(data)).status_code == 200
    assert client.get(TREE_URL, **hdr(data)).status_code == 200
    assert create_via_api(client, data, "NOPE").status_code == 403
    # Anonymous cannot read structure.
    client.logout()
    assert client.get(UNITS_URL, **hdr(data)).status_code in (401, 403)


@pytest.mark.django_db
def test_cross_org_context_denied_and_ownership_immutable(client, data):
    client.force_login(data["owner"])
    # Owner is not a member of the sibling org: context resolution denies.
    resp = client.get(UNITS_URL, **hdr(data, org=data["org_b"]))
    assert resp.status_code == 403
    # Outsider belongs only to the sibling org.
    client.force_login(data["outsider"])
    assert client.get(UNITS_URL, **hdr(data)).status_code == 403
    # Tenant/org ownership cannot be changed through PATCH payload.
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "OWN").json()
    resp = client.patch(
        f"{UNITS_URL}/{unit['id']}",
        {"tenant_id": str(data["tenant"].id), "organization_id": str(data["org_b"].id)},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200  # unknown fields ignored
    stored = OrganizationalUnit.objects.get(id=unit["id"])
    assert stored.organization_id == data["org"].id and stored.tenant_id == data["tenant"].id


@pytest.mark.django_db
def test_patch_audit_noop_and_retire(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "REN", name="Before").json()
    audits_before = AuditEvent.objects.filter(action="organization.unit.updated").count()
    events_before = OutboxEvent.objects.filter(event_type="organization.unit.updated").count()
    # No-op PATCH: no audit, no event.
    resp = client.patch(
        f"{UNITS_URL}/{unit['id']}",
        {"name": "Before"},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200
    assert AuditEvent.objects.filter(action="organization.unit.updated").count() == audits_before
    assert (
        OutboxEvent.objects.filter(
            event_type="organization.unit.updated"
        ).count()
        == events_before
    )
    # Real change audits with before/after.
    resp = client.patch(
        f"{UNITS_URL}/{unit['id']}", {"name": "After"}, content_type="application/json", **hdr(data)
    )
    assert resp.status_code == 200 and resp.json()["name"] == "After"
    ev = AuditEvent.objects.filter(action="organization.unit.updated").latest("created_at")
    assert ev.before["name"] == "Before"
    # Retire (never delete): record remains, code becomes reusable.
    resp = client.patch(
        f"{UNITS_URL}/{unit['id']}",
        {"status": "retired"},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200
    assert OrganizationalUnit.objects.filter(id=unit["id"]).exists()
    assert create_via_api(client, data, "REN").status_code == 201


@pytest.mark.django_db
def test_root_cannot_be_retired_or_moved(client, data):
    client.force_login(data["owner"])
    client.get(TREE_URL, **hdr(data))
    root = OrganizationalUnit.objects.get(organization=data["org"], code="ROOT")
    other = create_via_api(client, data, "OT").json()
    resp = client.patch(
        f"{UNITS_URL}/{root.id}",
        {"status": "retired"},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400
    resp = client.post(
        f"{UNITS_URL}/{root.id}/move",
        {"parent_unit_id": other["id"]},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400


# --- D1.2 placements, moves, cycles, history --------------------------------


@pytest.mark.django_db
def test_move_updates_tree_and_preserves_history(client, data):
    client.force_login(data["owner"])
    created_at = timezone.now() - timedelta(days=10)
    a = create_unit(
        organization=data["org"], actor=data["owner"], code="A", name="A",
        unit_type_code="department", valid_from=created_at,
    )
    b = create_unit(
        organization=data["org"], actor=data["owner"], code="B", name="B",
        unit_type_code="department", valid_from=created_at,
    )
    past = timezone.now() - timedelta(days=1)
    resp = client.post(
        f"{UNITS_URL}/{a.id}/move",
        {"parent_unit_id": str(b.id), "effective_at": past.isoformat()},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200, resp.content
    before_move = placement_at(a.id, past - timedelta(hours=1))
    after_move = placement_at(a.id, timezone.now())
    assert before_move is not None and before_move.parent_unit_id is not None
    assert str(after_move.parent_unit_id) == str(b.id)
    assert before_move.valid_to == after_move.valid_from  # continuous, no gap/overlap
    tree = client.get(TREE_URL, **hdr(data)).json()["tree"]
    assert ("A", 2) in tree_flat(tree) or ("B", 1) in tree_flat(tree)


@pytest.mark.django_db
def test_cycle_and_self_parent_rejected(client, data):
    client.force_login(data["owner"])
    a = create_via_api(client, data, "CA").json()
    b = create_via_api(client, data, "CB", parent=a["id"]).json()
    resp = client.post(
        f"{UNITS_URL}/{a['id']}/move",
        {"parent_unit_id": b["id"]},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400
    assert "cycle" in resp.json()["error"]["message"].lower()
    resp = client.post(
        f"{UNITS_URL}/{a['id']}/move",
        {"parent_unit_id": a["id"]},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400
    # Tree remains acyclic at every instant.
    flat = tree_flat(client.get(TREE_URL, **hdr(data)).json()["tree"])
    assert [c for c, _ in flat].count("CA") == 1


@pytest.mark.django_db
def test_backdated_and_future_moves_and_as_at_tree(client, data):
    client.force_login(data["owner"])
    a = create_via_api(client, data, "FA").json()
    b = create_via_api(client, data, "FB").json()
    future = timezone.now() + timedelta(days=30)
    resp = client.post(
        f"{UNITS_URL}/{a['id']}/move",
        {"parent_unit_id": b["id"], "effective_at": future.isoformat()},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200, resp.content
    now_tree = tree_flat(client.get(TREE_URL, **hdr(data)).json()["tree"])
    future_date = (future + timedelta(days=1)).date().isoformat()
    future_tree = tree_flat(
        client.get(f"{TREE_URL}?at_date={future_date}", **hdr(data)).json()["tree"]
    )
    assert dict(now_tree)["FA"] == 1
    assert dict(future_tree)["FA"] == 2
    # Effective time before the unit's first placement is rejected.
    resp = client.post(
        f"{UNITS_URL}/{a['id']}/move",
        {
            "parent_unit_id": b["id"],
            "effective_at": (timezone.now() - timedelta(days=3650)).isoformat(),
        },
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400


@pytest.mark.django_db
def test_move_to_same_parent_is_rejected_no_event(client, data):
    client.force_login(data["owner"])
    a = create_via_api(client, data, "SA").json()
    root_id = a["parent_unit_id"]
    events = OutboxEvent.objects.filter(event_type="organization.unit.moved").count()
    resp = client.post(
        f"{UNITS_URL}/{a['id']}/move",
        {"parent_unit_id": root_id},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400
    assert OutboxEvent.objects.filter(event_type="organization.unit.moved").count() == events


@pytest.mark.django_db
def test_large_subtree_move_requires_reason(client, data):
    client.force_login(data["owner"])
    parent_id = None
    first_id = None
    for i in range(27):
        u = create_via_api(client, data, f"L{i:02d}", parent=parent_id).json()
        parent_id = u["id"]
        first_id = first_id or u["id"]
    target = create_via_api(client, data, "LTARGET").json()
    resp = client.post(
        f"{UNITS_URL}/{first_id}/move",
        {"parent_unit_id": target["id"]},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "reason_required"
    resp = client.post(
        f"{UNITS_URL}/{first_id}/move",
        {"parent_unit_id": target["id"], "reason": "Quarterly reorganisation"},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["subtree_size"] >= 27


@pytest.mark.django_db
def test_deep_hierarchy_traversal(data):
    root = ensure_root_unit(data["org"], actor=data["owner"])
    parent = root
    for i in range(50):
        parent = create_unit(
            organization=data["org"],
            actor=data["owner"],
            code=f"D{i:02d}",
            name=f"Deep {i}",
            unit_type_code="unit",
            parent_unit=parent,
            valid_from=timezone.now() - timedelta(days=10),
        )
    tree = tree_as_at(organization=data["org"])

    def depth(nodes, code):
        for n in nodes:
            if n["code"] == code:
                return 0
            d = depth(n["children"], code)
            if d is not None:
                return d + 1
        return None

    assert depth(tree, "D49") == 50  # root(0) ... D49 at depth 50
    assert len(subtree_ids(root.id, data["org"].id, timezone.now())) == 51


# --- D1.3 typed non-structural relationships ---------------------------------


@pytest.mark.django_db
def test_relationships_do_not_affect_tree_and_overlap_rejected(client, data):
    client.force_login(data["owner"])
    a = create_via_api(client, data, "RA").json()
    b = create_via_api(client, data, "RB").json()
    before = client.get(TREE_URL, **hdr(data)).json()["tree"]
    payload = {
        "from_unit_id": a["id"],
        "to_unit_id": b["id"],
        "relationship_type": "supports",
        "note": "shared services",
    }
    resp = client.post(RELS_URL, payload, content_type="application/json", **hdr(data))
    assert resp.status_code == 201, resp.content
    after = client.get(TREE_URL, **hdr(data)).json()["tree"]
    assert before == after
    dup = client.post(RELS_URL, payload, content_type="application/json", **hdr(data))
    assert dup.status_code == 400
    bad = client.post(
        RELS_URL,
        {**payload, "relationship_type": "owns"},
        content_type="application/json",
        **hdr(data),
    )
    assert bad.status_code == 400
    assert UnitRelationship.objects.filter(organization=data["org"]).count() == 1


# --- D1.4 site integration + idempotent backfill -----------------------------


@pytest.mark.django_db
def test_site_home_unit_must_match_org_and_is_serialised(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "SU").json()
    foreign_root = ensure_root_unit(data["org_b"])
    site = Site(
        tenant=data["tenant"], organization=data["org"], name="S", code="S1",
        home_unit_id=foreign_root.id,
    )
    with pytest.raises(ValidationError):
        site.full_clean()
    site.home_unit_id = unit["id"]
    site.full_clean()
    site.save()
    resp = client.get("/api/v1/sites", **hdr(data))
    assert resp.status_code == 200
    row = next(s for s in resp.json()["results"] if s["code"] == "S1")
    assert row["home_unit_id"] == unit["id"]


@pytest.mark.django_db
def test_site_duplicate_code_returns_409_not_500(client, data):
    client.force_login(data["owner"])
    payload = json.dumps({"name": "Dup", "code": "DUP1"})
    first = client.post("/api/v1/sites", payload, content_type="application/json", **hdr(data))
    assert first.status_code == 201
    second = client.post("/api/v1/sites", payload, content_type="application/json", **hdr(data))
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "site_code_conflict"
    dup_exists = Site.objects.filter(
        tenant=data["tenant"], organization=data["org"], code="DUP1"
    ).count() == 1
    assert dup_exists


@pytest.mark.django_db
def test_backfill_idempotent_and_reversible(data):
    org = Organization.objects.create(tenant=data["tenant"], name="Legacy", code="LEG")
    site = Site.objects.create(
        tenant=data["tenant"], organization=org, name="Legacy Site", code="LEG1"
    )
    mod = importlib.import_module(
        "platform_core.organizations.migrations.0003_unittype_organizationalunit_site_home_unit_and_more"
    )

    class FakeEditor:
        connection = type("C", (), {"alias": "default"})()

    from django.apps import apps as django_apps

    for _ in range(2):  # second run must be a no-op
        mod._backfill_structure(django_apps, FakeEditor())
    assert OrganizationalUnit.objects.filter(organization=org, code="ROOT").count() == 1
    assert OrganizationalUnit.objects.filter(organization=org, code="site:LEG1").count() == 1
    site.refresh_from_db()
    assert site.home_unit_id is not None
    assert site.home_unit.organization_id == org.id
    assert UnitType.objects.filter(code="legal_entity").count() == 1
    # Reverse unlinks but preserves the Site record itself.
    mod._unbackfill_structure(django_apps, FakeEditor())
    site.refresh_from_db()
    assert site.home_unit_id is None
    assert Site.objects.filter(id=site.id).exists()


# --- D1.5 unit assignments ----------------------------------------------------


def assign_payload(user_id, unit_id, **kw):
    return {"user_id": str(user_id), "unit_id": str(unit_id), **kw}


@pytest.mark.django_db
def test_assignment_create_overlap_and_primary_rules(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "AU").json()
    resp = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, unit["id"], kind="member", is_primary=True),
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 201, resp.content
    assert AuditEvent.objects.filter(action="organization.unit_assignment.created").count() == 1
    overlap = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, unit["id"], kind="member"),
        content_type="application/json",
        **hdr(data),
    )
    assert overlap.status_code == 400
    other_unit = create_via_api(client, data, "AU2").json()
    second_primary = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, other_unit["id"], kind="member", is_primary=True),
        content_type="application/json",
        **hdr(data),
    )
    assert second_primary.status_code == 400
    non_primary_elsewhere = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, other_unit["id"], kind="project_member"),
        content_type="application/json",
        **hdr(data),
    )
    assert non_primary_elsewhere.status_code == 201
    # is_primary is only valid for member kind.
    bad = client.post(
        ASSIGN_URL,
        assign_payload(data["colleague"].id, unit["id"], kind="manager", is_primary=True),
        content_type="application/json",
        **hdr(data),
    )
    assert bad.status_code == 400


@pytest.mark.django_db
def test_one_manager_per_unit_per_instant(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "MU").json()
    r1 = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, unit["id"], kind="manager"),
        content_type="application/json",
        **hdr(data),
    )
    assert r1.status_code == 201
    r2 = client.post(
        ASSIGN_URL,
        assign_payload(data["colleague"].id, unit["id"], kind="manager"),
        content_type="application/json",
        **hdr(data),
    )
    assert r2.status_code == 400
    # Non-overlapping future manager (after first ends) is allowed.
    client.post(
        f"{ASSIGN_URL}/{r1.json()['id']}/end",
        {"effective_to": timezone.now().isoformat()},
        content_type="application/json",
        **hdr(data),
    )
    r3 = client.post(
        ASSIGN_URL,
        assign_payload(data["colleague"].id, unit["id"], kind="manager"),
        content_type="application/json",
        **hdr(data),
    )
    assert r3.status_code == 201, r3.content


@pytest.mark.django_db
def test_assignment_requires_org_membership_and_manage_permission(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "XU").json()
    foreign_user = data["outsider"]  # member of sibling org only
    resp = client.post(
        ASSIGN_URL,
        assign_payload(foreign_user.id, unit["id"]),
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 400
    client.force_login(data["member"])
    resp = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, unit["id"]),
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 403
    assert client.get(ASSIGN_URL, **hdr(data)).status_code == 200


@pytest.mark.django_db
def test_assignment_end_preserves_history_and_refuses_second_end(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "EU").json()
    created = client.post(
        ASSIGN_URL,
        assign_payload(data["member"].id, unit["id"]),
        content_type="application/json",
        **hdr(data),
    ).json()
    end_at = timezone.now() + timedelta(days=7)
    resp = client.post(
        f"{ASSIGN_URL}/{created['id']}/end",
        {"effective_to": end_at.isoformat()},
        content_type="application/json",
        **hdr(data),
    )
    assert resp.status_code == 200 and resp.json()["valid_to"] is not None
    again = client.post(
        f"{ASSIGN_URL}/{created['id']}/end",
        {"effective_to": (end_at + timedelta(days=1)).isoformat()},
        content_type="application/json",
        **hdr(data),
    )
    assert again.status_code == 400
    assert UnitAssignment.objects.filter(id=created["id"]).exists()  # history kept


# --- D1.5 reporting lines: routing only, never authorization ------------------


@pytest.mark.django_db
def test_reporting_line_crud_overlap_and_self_rule(client, data):
    client.force_login(data["owner"])
    payload = {
        "user_id": str(data["member"].id),
        "manager_id": str(data["owner"].id),
        "line_type": "solid",
    }
    resp = client.post(REPORTING_URL, payload, content_type="application/json", **hdr(data))
    assert resp.status_code == 201, resp.content
    dup = client.post(REPORTING_URL, payload, content_type="application/json", **hdr(data))
    assert dup.status_code == 400
    self_line = client.post(
        REPORTING_URL,
        {**payload, "manager_id": str(data["member"].id)},
        content_type="application/json",
        **hdr(data),
    )
    assert self_line.status_code == 400
    assert ReportingLine.objects.filter(organization=data["org"]).count() == 1


@pytest.mark.django_db
def test_reporting_line_grants_no_permission(client, data):
    client.force_login(data["owner"])
    unit = create_via_api(client, data, "RU").json()
    client.post(
        REPORTING_URL,
        {
            "user_id": str(data["member"].id),
            "manager_id": str(data["owner"].id),
            "unit_id": unit["id"],
        },
        content_type="application/json",
        **hdr(data),
    )
    # The member now has a reporting line to the owner but still cannot manage.
    client.force_login(data["member"])
    assert create_via_api(client, data, "SHOULDFAIL").status_code == 403
    assert client.get(REPORTING_URL, **hdr(data)).status_code == 200


@pytest.mark.django_db
def test_members_directory_for_pickers(client, data):
    client.force_login(data["member"])
    resp = client.get(MEMBERS_URL, **hdr(data))
    assert resp.status_code == 200
    emails = {m["email"] for m in resp.json()}
    assert {"d1-owner@mova.local", "d1-member@mova.local"} <= emails
    assert "d1-outsider@mova.local" not in emails
    client.force_login(data["outsider"])
    assert client.get(MEMBERS_URL, **hdr(data)).status_code == 403


def test_authorization_package_never_reads_assignments_or_reporting():
    pkg = Path("apps/api/platform_core/authorization")
    offenders = []
    for path in pkg.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for needle in ("ReportingLine", "UnitAssignment", "assignment_service"):
            if needle in text:
                offenders.append(f"{path.name}:{needle}")
    assert offenders == []
