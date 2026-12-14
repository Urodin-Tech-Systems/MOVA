from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from platform_core.identity.models import TenantMembership
from platform_core.organizations.models import Organization, OrganizationalUnit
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
    # Denormalised from the Tier-3 registry classification (display/query
    # only; registry.py remains the source of truth -- ADR-029/034).
    inheritance = models.CharField(max_length=16, default="none", db_default="none")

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
        UNIT = "unit", "Unit"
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
    # D2 (ADR-029): exactly one scope target per row. For ``unit`` scopes
    # ``organization`` is denormalised to the unit's organization so the
    # existing tenant/org FORCE-RLS policies keep applying unchanged.
    unit = models.ForeignKey(
        OrganizationalUnit,
        on_delete=models.PROTECT,
        related_name="access_scopes",
        null=True,
        blank=True,
    )
    scope_type = models.CharField(max_length=32, choices=ScopeType.choices)
    # Deprecated in D2: retained for compatibility, never read by the
    # evaluator. Descendant reach is governed by the per-permission
    # inheritance policy in the registry (ADR-029), not this flag.
    include_descendants = models.BooleanField(default=False)
    label = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "access_scopes"
        ordering = ["tenant_id", "scope_type", "id"]
        indexes = [
            models.Index(fields=["tenant", "unit"], name="idx_access_scope_unit"),
            models.Index(fields=["tenant", "organization"], name="idx_access_scope_org"),
            models.Index(fields=["tenant", "scope_type"], name="idx_access_scope_type"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        scope_type="tenant",
                        organization__isnull=True,
                        unit__isnull=True,
                    )
                    | Q(scope_type="organization", organization__isnull=False)
                    | Q(
                        scope_type="unit",
                        unit__isnull=False,
                        organization__isnull=False,
                    )
                    | Q(scope_type="self", unit__isnull=True)
                ),
                name="access_scope_type_matches_organization",
            ),
            models.UniqueConstraint(
                fields=["tenant", "unit"],
                condition=Q(scope_type="unit"),
                name="uniq_unit_scope_per_tenant_unit",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError({"organization": "Organization must belong to the scope tenant."})
        if self.scope_type == self.ScopeType.TENANT and self.organization_id:
            raise ValidationError({"organization": "Tenant scope must not name an organization."})
        if self.scope_type == self.ScopeType.TENANT and self.unit_id:
            raise ValidationError({"unit": "Tenant scope must not name a unit."})
        if self.scope_type == self.ScopeType.ORGANIZATION and not self.organization_id:
            raise ValidationError({"organization": "Organization scope requires an organization."})
        if self.scope_type == self.ScopeType.ORGANIZATION and self.unit_id:
            raise ValidationError({"unit": "Organization scope must not name a unit."})
        if self.scope_type == self.ScopeType.SELF and self.unit_id:
            raise ValidationError({"unit": "Self scope must not name a unit."})
        if self.scope_type == self.ScopeType.UNIT:
            if not self.unit_id:
                raise ValidationError({"unit": "Unit scope requires a unit."})
            if not self.organization_id:
                raise ValidationError({"organization": "Unit scope requires its organization."})
            if self.unit.tenant_id != self.tenant_id:
                raise ValidationError({"unit": "Unit must belong to the scope tenant."})
            if self.unit.organization_id != self.organization_id:
                raise ValidationError(
                    {"organization": "Unit scope organization must match the unit organization."}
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
    version = models.PositiveIntegerField(default=1, db_default=1)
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
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="role_permissions")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(
        Permission, on_delete=models.PROTECT, related_name="role_permissions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "role_permissions"
        ordering = ["role_id", "permission_id"]
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_permission")
        ]

    def clean(self) -> None:
        super().clean()
        if self.role.tenant_id != self.tenant_id:
            raise ValidationError({"role": "Role must belong to the same tenant."})


class RoleAssignment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="role_assignments")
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
    version = models.PositiveIntegerField(default=1, db_default=1)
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


class GovernanceChange(models.Model):
    """Minimal Tier-2 maker-checker proposal (ADR-034), D2 only.

    This is deliberately NOT a generic workflow engine (ADR-032 owns
    workflow definitions/execution in D4). It records before/after state,
    an impact-preview snapshot, the expected target version and the
    maker/checker separation for a single configuration change.
    Revocations/suspensions never pass through here (always Tier-1).
    """

    class ChangeType(models.TextChoices):
        ROLE_CREATE = "role_create", "Create role"
        ROLE_PERMISSIONS = "role_permissions", "Role permissions"
        SENSITIVE_BOUNDARY = "sensitive_boundary", "Sensitive boundary"
        ASSIGNMENT_CREATE = "assignment_create", "Create assignment"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        APPLIED = "applied", "Applied"
        APPLY_FAILED = "apply_failed", "Apply failed"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="governance_changes")
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="governance_changes",
        null=True,
        blank=True,
    )
    change_type = models.CharField(max_length=48, choices=ChangeType.choices)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=128, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    preview = models.JSONField(default=dict, blank=True)
    reason = models.TextField()
    maker = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="governance_changes_made",
    )
    checker = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="governance_changes_checked",
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.PENDING)
    effective_at = models.DateTimeField(null=True, blank=True)
    expected_version = models.IntegerField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1, db_default=1)
    failure_reason = models.TextField(blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "governance_changes"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "status"], name="idx_govchange_tenant_status"),
            models.Index(fields=["tenant", "organization"], name="idx_govchange_tenant_org"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError(
                {"organization": "Governance organization must belong to the tenant."}
            )
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "A reason is required for Tier-2 changes."})
        if self.maker_id and self.checker_id and self.maker_id == self.checker_id:
            raise ValidationError({"checker": "Maker and checker must be different users."})

    def __str__(self) -> str:
        return f"{self.change_type}:{self.target_id or '-'} ({self.status})"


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
            raise ValidationError({"from_assignment": "Assignment must belong to the tenant."})
        if self.tenant_id != self.to_membership.tenant_id:
            raise ValidationError({"to_membership": "Membership must belong to the tenant."})
        if self.effective_from and self.effective_to:
            if self.effective_to <= self.effective_from:
                raise ValidationError(
                    {"effective_to": "Effective-to must be after effective-from."}
                )
