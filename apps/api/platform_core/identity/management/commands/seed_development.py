"""Seed a local development tenant, organization, user and site.

This is local development tooling only. It must never be run against a
production database. Prefer SEED_DATABASE_URL (bootstrap/superuser) so seeding
is not constrained by RLS.
"""
from __future__ import annotations

import os

from django.conf import settings
from django.core.management.base import BaseCommand

from platform_core.authorization.bootstrap import (
    ensure_assignment,
    ensure_system_roles,
    role_for_code,
)
from platform_core.authorization.registry import normalize_legacy_role
from platform_core.identity.models import OrganizationMembership, TenantMembership, User
from platform_core.organizations.models import (
    Organization,
    OrganizationalUnit,
    Site,
    UnitPlacement,
    UnitType,
)
from platform_core.tenants.models import Tenant


class Command(BaseCommand):
    help = "Seed a local development tenant, organization, user and site."

    def handle(self, *args, **options):
        db = "seed" if "seed" in settings.DATABASES else "default"
        email = os.environ.get("MOVA_DEV_ADMIN_EMAIL", "admin@mova.local")
        password = os.environ.get("MOVA_DEV_ADMIN_PASSWORD", "mova-dev-password")

        tenant, _ = Tenant.objects.using(db).get_or_create(
            slug="demo", defaults={"name": "Demo Tenant"}
        )
        organization, _ = Organization.objects.using(db).get_or_create(
            tenant=tenant, code="HQ", defaults={"name": "Head Office"}
        )
        user, created = User.objects.using(db).get_or_create(
            email=email,
            defaults={"full_name": "MOVA Development Administrator", "is_staff": True},
        )
        if created:
            user.set_password(password)
            user.save(using=db)
        tenant_membership, _ = TenantMembership.objects.using(db).get_or_create(
            tenant=tenant, user=user, defaults={"role": "owner"}
        )
        org_membership, _ = OrganizationMembership.objects.using(db).get_or_create(
            tenant=tenant, organization=organization, user=user, defaults={"role": "owner"}
        )
        ensure_system_roles(tenant, using=db)
        ensure_assignment(
            tenant,
            tenant_membership,
            role_for_code(
                tenant, normalize_legacy_role(tenant_membership.role), using=db
            ),
            scope_type="tenant",
            source="seed",
            using=db,
        )
        ensure_assignment(
            tenant,
            tenant_membership,
            role_for_code(tenant, normalize_legacy_role(org_membership.role), using=db),
            scope_type="organization",
            organization=organization,
            source="seed",
            using=db,
        )
        site, _ = Site.objects.using(db).get_or_create(
            tenant=tenant,
            organization=organization,
            code="HQ-01",
            defaults={"name": "Head Office Site"},
        )
        # D1: idempotently link the seeded site to organisational structure
        # (same sequence as the D1.4 migration backfill: types -> root ->
        # site unit -> Site.home_unit). Re-running creates no duplicates.
        legal_entity = UnitType.objects.using(db).get_or_create(
            code="legal_entity", defaults={"label": "Legal entity", "can_contain": True}
        )[0]
        root, _ = OrganizationalUnit.objects.using(db).get_or_create(
            tenant_id=tenant.id,
            organization=organization,
            code="ROOT",
            defaults={"unit_type": legal_entity, "name": organization.name},
        )
        UnitPlacement.objects.using(db).get_or_create(
            unit=root,
            valid_from=organization.created_at,
            defaults={
                "tenant_id": tenant.id,
                "organization": organization,
                "parent_unit": None,
                "reason": "Organisation root (D1 seed).",
            },
        )
        site_type = UnitType.objects.using(db).get_or_create(
            code="site",
            defaults={"label": "Site", "can_contain": True, "is_location": True},
        )[0]
        site_unit, _ = OrganizationalUnit.objects.using(db).get_or_create(
            tenant_id=tenant.id,
            organization=organization,
            code=f"site:{site.code}",
            defaults={"unit_type": site_type, "name": site.name},
        )
        UnitPlacement.objects.using(db).get_or_create(
            unit=site_unit,
            valid_from=site.created_at,
            defaults={
                "tenant_id": tenant.id,
                "organization": organization,
                "parent_unit": root,
                "reason": "Site home unit (D1 seed).",
            },
        )
        if site.home_unit_id != site_unit.id:
            site.home_unit = site_unit
            site.save(using=db, update_fields=["home_unit", "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded tenant '{tenant.slug}', organization '{organization.code}', "
                f"user '{email}'. Set the password with MOVA_DEV_ADMIN_PASSWORD."
            )
        )
