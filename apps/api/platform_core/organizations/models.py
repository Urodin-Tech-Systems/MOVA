from __future__ import annotations

from django.db import models

from platform_core.tenants.models import Tenant
from shared.ids import uuid7


class Organization(models.Model):
    """Legal or operational entity inside a tenant."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="organizations")
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=64)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organizations"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], name="uniq_organization_tenant_code"
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Site(models.Model):
    """Foundation probe for an organization-scoped record.

    This is intentionally minimal. The full organization CMS (sites, warehouses,
    cost centres, etc.) is Phase 1 scope.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="sites")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="sites"
    )
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=64)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "sites"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "organization", "code"],
                name="uniq_site_tenant_org_code",
            )
        ]

    def __str__(self) -> str:
        return self.name
