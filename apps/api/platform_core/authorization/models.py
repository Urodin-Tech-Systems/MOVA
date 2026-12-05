from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from platform_core.identity.models import TenantMembership
from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from shared.ids import uuid7


class Permission(models.Model):
    """Platform-wide action catalogue. Seeded from the code registry."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    code = models.CharField(max_length=128, unique=True)
    module = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    is_sensitive = models.BooleanField(default=False)

    class Meta:
        db_table = "permissions"
        ordering = ["module", "code"]

    def __str__(self) -> str:
        return self.code


class AccessScope(models.Model):
    """The boundary within which an assignment grants its permissions."""

    class ScopeType(models.TextChoices):
        TENANT = "tenant", "Tenant"
        ORGANIZATION = "organization", "Organization"
        SELF = "self", "Self"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="access_scopes")
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="access_scopes",
        null=True,
        blank=True,
    )
    scope_type = models.CharField(max_length=32, choices=ScopeType.choices)
    include_descendants = models.BooleanField(default=False)
    label = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "access_scopes"
        ordering = ["tenant_id", "scope_type", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(scope_type="tenant", organization__isnull=True)
                    | Q(scope_type="organization", organization__isnull=False)
                    | Q(scope_type="self")
                ),
                name="access_scope_type_matches_organization",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError(
                {"organization": "Organization must belong to the scope tenant."}
            )
        if self.scope_type == self.ScopeType.TENANT and self.organization_id:
            raise ValidationError(
                {"organization": "Tenant scope must not name an organization."}
            )
        if self.scope_type == self.ScopeType.ORGANIZATION and not self.organization_id:
            raise ValidationError(
                {"organization": "Organization scope requires an organization."}
            )

    def covers_organization(self, organization_id) -> bool:
        if not organization_id:
            return False
        if self.scope_type == self.ScopeType.TENANT:
            return True
        return self.organization_id == organization_id

    def __str__(self) -> str:
        return f"{self.scope_type}:{self.organization_id or self.tenant_id}"


class Role(models.Model):
    """Tenant or organization role. Coding a role is explicit authorization."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="roles")
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="roles",
        null=True,
        blank=True,
    )
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    is_system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "roles"
        ordering = ["tenant_id", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"],
                condition=Q(organization__isnull=True),
                name="uniq_tenant_role_code",
            ),
            models.UniqueConstraint(
                fields=["tenant", "organization", "code"],
                condition=Q(organization__isnull=False),
                name="uniq_organization_role_code",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError(
                {"organization": "Role organization must belong to the role tenant."}
            )

    def __str__(self) -> str:
        return self.code


class RolePermission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="role_permissions"
    )
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(
        Permission, on_delete=models.PROTECT, related_name="role_permissions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "role_permissions"
        ordering = ["role_id", "permission_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["role", "permission"], name="uniq_role_permission"
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.role.tenant_id != self.tenant_id:
            raise ValidationError({"role": "Role must belong to the same tenant."})


class RoleAssignment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="role_assignments"
    )
    membership = models.ForeignKey(
        TenantMembership, on_delete=models.CASCADE, related_name="role_assignments"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="assignments")
    scope = models.ForeignKey(
        AccessScope, on_delete=models.PROTECT, related_name="role_assignments"
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    effective_from = models.DateTimeField(null=True, blank=True)
    effective_to = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="role_assignments_made",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True)
    source = models.CharField(max_length=64, default="api")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "role_assignments"
        ordering = ["tenant_id", "membership_id", "role_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "role", "scope"],
                condition=Q(status="active"),
                name="uniq_active_role_assignment",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.tenant_id != self.membership.tenant_id:
            raise ValidationError({"membership": "Membership must belong to the tenant."})
        if self.tenant_id != self.role.tenant_id:
            raise ValidationError({"role": "Role must belong to the tenant."})
        if self.tenant_id != self.scope.tenant_id:
            raise ValidationError({"scope": "Scope must belong to the tenant."})
        if self.role.organization_id and self.scope.organization_id != self.role.organization_id:
            raise ValidationError(
                {"scope": "Organization role must be assigned in its organization."}
            )
        if self.effective_from and self.effective_to:
            if self.effective_to <= self.effective_from:
                raise ValidationError(
                    {"effective_to": "Effective-to must be after effective-from."}
                )

    def __str__(self) -> str:
        return f"{self.membership_id}:{self.role.code}"


class Delegation(models.Model):
    """Temporary delegation from an existing assignment to another membership."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="delegations")
    from_assignment = models.ForeignKey(
        RoleAssignment, on_delete=models.CASCADE, related_name="delegations"
    )
    to_membership = models.ForeignKey(
        TenantMembership, on_delete=models.CASCADE, related_name="delegations_received"
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    effective_from = models.DateTimeField(null=True, blank=True)
    effective_to = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegations_made",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "delegations"
        ordering = ["tenant_id", "created_at"]

    def clean(self) -> None:
        super().clean()
        if self.tenant_id != self.from_assignment.tenant_id:
            raise ValidationError(
                {"from_assignment": "Assignment must belong to the tenant."}
            )
        if self.tenant_id != self.to_membership.tenant_id:
            raise ValidationError(
                {"to_membership": "Membership must belong to the tenant."}
            )
        if self.effective_from and self.effective_to:
            if self.effective_to <= self.effective_from:
                raise ValidationError(
                    {"effective_to": "Effective-to must be after effective-from."}
                )
