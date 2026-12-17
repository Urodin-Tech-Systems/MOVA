"""Increment 1.2-D3.1 genuine PostgreSQL concurrency tests.

Runs the real API through per-thread Django test clients against a
PostgreSQL test database (TEST_DATABASE_URL). Skipped -- never faked --
when Django is not targeting PostgreSQL.
"""

from __future__ import annotations

import threading

import pytest
from django.db import connection


def _require_pg():
    if connection.vendor != "postgresql":
        pytest.skip("Django test database is not PostgreSQL")


@pytest.fixture()
def d31pg(db, request):
    def _reseed_unit_types():
        # transaction=True tests flush all tables at teardown, including
        # migration-seeded UnitTypes other tests rely on. Restore them.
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
    from platform_core.authorization.bootstrap import (
        ensure_assignment,
        ensure_system_roles,
    )
    from platform_core.authorization.governance import propose_change
    from platform_core.authorization.models import GovernanceChange
    from platform_core.identity.models import OrganizationMembership, TenantMembership, User
    from platform_core.organizations.models import Organization
    from platform_core.tenants.context import tenant_context
    from platform_core.tenants.models import Tenant

    tenant = Tenant.objects.create(name="D31 PG", slug="d31-pg")
    org = Organization.objects.create(tenant=tenant, name="D31 PG Org", code="D31PG")

    def make_user(email):
        user = User.objects.create_user(email=email, password="test-pass")
        tm = TenantMembership.objects.create(tenant=tenant, user=user, role="owner")
        OrganizationMembership.objects.create(
            tenant=tenant, organization=org, user=user, role="owner"
        )
        return user, tm

    maker, maker_tm = make_user("d31pg-maker@mova.local")
    checker_a, _ = make_user("d31pg-checker-a@mova.local")
    checker_b, _ = make_user("d31pg-checker-b@mova.local")
    roles = ensure_system_roles(tenant)
    for user in (maker, checker_a, checker_b):
        tm = TenantMembership.objects.get(user=user, tenant=tenant)
        ensure_assignment(tenant, tm, roles["owner"], scope_type="tenant")
    with tenant_context(tenant.id, org.id):
        change = propose_change(
            tenant=tenant, organization=org,
            change_type=GovernanceChange.ChangeType.ROLE_CREATE,
            target_type="role", target_id="",
            before=None,
            after={
                "code": "d31-pg-role", "name": "PG Role",
                "permission_codes": ["organization.site.create"],
            },
            reason="Concurrency probe.", maker=maker,
        )
    return {"tenant": tenant, "org": org, "maker": maker,
            "checker_a": checker_a, "checker_b": checker_b, "change": change}


@pytest.mark.django_db(transaction=True)
def test_concurrent_dual_approve_exactly_one_applies(d31pg):
    _require_pg()
    from django.db import close_old_connections
    from django.test import Client

    from platform_core.authorization.models import GovernanceChange, Role

    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def worker(label, user):
        close_old_connections()
        client = Client()
        client.force_login(user)
        barrier.wait(timeout=10)
        resp = client.post(
            f"/api/v1/authorization/governance-changes/{d31pg['change'].id}/approve",
            data={}, content_type="application/json",
            HTTP_X_ORGANIZATION_ID=str(d31pg["org"].id),
        )
        results[label] = resp.status_code
        close_old_connections()

    threads = [
        threading.Thread(target=worker, args=("a", d31pg["checker_a"])),
        threading.Thread(target=worker, args=("b", d31pg["checker_b"])),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(results.values()) == [200, 409], results
    change = GovernanceChange.objects.get(id=d31pg["change"].id)
    assert change.status == "applied"
    assert Role.objects.filter(
        tenant=d31pg["tenant"], code="d31-pg-role"
    ).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_role_rename_exactly_one_wins(d31pg):
    _require_pg()
    from django.db import close_old_connections
    from django.test import Client

    from platform_core.authorization.models import Role

    role = Role.objects.create(
        tenant=d31pg["tenant"], organization=d31pg["org"],
        code="d31-pg-plain", name="Plain",
    )
    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def worker(label, user, name):
        close_old_connections()
        client = Client()
        client.force_login(user)
        barrier.wait(timeout=10)
        resp = client.patch(
            f"/api/v1/roles/{role.id}",
            data={"name": name, "expected_version": role.version},
            content_type="application/json",
            HTTP_X_ORGANIZATION_ID=str(d31pg["org"].id),
        )
        results[label] = resp.status_code
        close_old_connections()

    threads = [
        threading.Thread(target=worker, args=("a", d31pg["checker_a"], "Name A")),
        threading.Thread(target=worker, args=("b", d31pg["checker_b"], "Name B")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(results.values()) == [200, 409], results
    role.refresh_from_db()
    assert role.version == 2
