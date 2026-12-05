from __future__ import annotations

import pytest
from django.core.management import call_command

from platform_core.authorization.models import Role, RoleAssignment
from platform_core.identity.models import (
    OrganizationMembership,
    TenantMembership,
    User,
)
from platform_core.organizations.models import Organization, Site
from platform_core.tenants.models import Tenant


@pytest.mark.django_db
def test_seed_development_is_idempotent():
    call_command("seed_development", verbosity=0)
    call_command("seed_development", verbosity=0)

    tenant = Tenant.objects.get(slug="demo")
    organization = Organization.objects.get(tenant=tenant, code="HQ")
    user = User.objects.get(email="admin@mova.local")

    assert Tenant.objects.filter(slug="demo").count() == 1
    assert Organization.objects.filter(tenant=tenant, code="HQ").count() == 1
    assert User.objects.filter(email="admin@mova.local").count() == 1
    assert TenantMembership.objects.filter(tenant=tenant, user=user).count() == 1
    assert (
        OrganizationMembership.objects.filter(
            tenant=tenant, organization=organization, user=user
        ).count()
        == 1
    )
    assert (
        Site.objects.filter(
            tenant=tenant, organization=organization, code="HQ-01"
        ).count()
        == 1
    )
    assert (
        Role.objects.filter(
            tenant=tenant, code__in=["owner", "admin", "member"]
        ).count()
        == 3
    )
    assert (
        RoleAssignment.objects.filter(tenant=tenant, membership__user=user).count()
        == 2
    )
