from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from platform_core.organizations.models import Organization
from platform_core.tenants.models import Tenant
from shared.ids import uuid7


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra):
        if not email:
            raise ValueError("An email address is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True")
        if extra.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True")
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Custom user model. Must exist before any tenant membership."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "users"
        ordering = ["email"]

    def __str__(self) -> str:
        return self.email


class PlatformAdminAssignment(models.Model):
    """Explicit platform role. Django superuser status never grants API access."""

    class Role(models.TextChoices):
        PLATFORM_ADMIN = "platform_admin", "Platform administrator"
        SUPPORT = "support", "Support operator"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    user = models.ForeignKey(
        "identity.User", on_delete=models.CASCADE, related_name="platform_admin_assignments"
    )
    role = models.CharField(max_length=64, choices=Role.choices)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    effective_from = models.DateTimeField(null=True, blank=True)
    effective_to = models.DateTimeField(null=True, blank=True)
    granted_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        related_name="platform_admin_assignments_made",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "platform_admin_assignments"
        ordering = ["user_id", "role"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "role"],
                condition=models.Q(status="active"),
                name="uniq_active_platform_admin_assignment",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.effective_from and self.effective_to:
            if self.effective_to <= self.effective_from:
                raise ValidationError(
                    {"effective_to": "Effective-to must be after effective-from."}
                )

    def __str__(self) -> str:
        return f"{self.user_id}:{self.role}"


class TenantMembership(models.Model):
    """Active membership is required to resolve tenant context."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        "identity.User", on_delete=models.CASCADE, related_name="tenant_memberships"
    )
    role = models.CharField(max_length=64, default="member")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "tenant_memberships"
        ordering = ["tenant_id", "user_id"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="uniq_tenant_membership")
        ]


class OrganizationMembership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="organization_memberships"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    user = models.ForeignKey(
        "identity.User",
        on_delete=models.CASCADE,
        related_name="organization_memberships",
    )
    role = models.CharField(max_length=64, default="member")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "organization_memberships"
        ordering = ["organization_id", "user_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"],
                name="uniq_organization_membership",
            )
        ]


class UnitAssignment(models.Model):
    """Effective-dated person-to-unit assignment (D1, ADR-028).

    Distinct from organization membership (the gate) and from roles.
    """

    class Kind(models.TextChoices):
        MEMBER = "member", "Member"
        MANAGER = "manager", "Manager"
        DEPUTY_MANAGER = "deputy_manager", "Deputy manager"
        ACTING_MANAGER = "acting_manager", "Acting manager"
        FUNCTIONAL_LEAD = "functional_lead", "Functional lead"
        OPERATIONAL_LEAD = "operational_lead", "Operational lead"
        PROJECT_MEMBER = "project_member", "Project member"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="unit_assignments")
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.PROTECT, related_name="unit_assignments"
    )
    user = models.ForeignKey(
        "identity.User", on_delete=models.PROTECT, related_name="unit_assignments"
    )
    unit = models.ForeignKey(
        "organizations.OrganizationalUnit",
        on_delete=models.PROTECT,
        related_name="unit_assignments",
    )
    kind = models.CharField(max_length=32, choices=Kind.choices, default=Kind.MEMBER)
    is_primary = models.BooleanField(default=False)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    assigned_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        related_name="unit_assignments_made",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "unit_assignments"
        ordering = ["organization_id", "user_id", "valid_from"]
        indexes = [
            models.Index(
                fields=["tenant", "organization", "unit", "kind"], name="idx_uassign_unit_kind"
            ),
            models.Index(fields=["tenant", "organization", "user"], name="idx_uassign_user"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gt=models.F("valid_from")),
                name="unit_assignment_valid_range",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if (
            self.organization_id
            and self.unit_id
            and self.unit.organization_id != self.organization_id
        ):
            raise ValidationError({"unit": "Unit must belong to the assignment organization."})
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError({"organization": "Organization must belong to the tenant."})
        if self.is_primary and self.kind != self.Kind.MEMBER:
            raise ValidationError({"is_primary": "Only member assignments may be primary."})
        if self.valid_to and self.valid_from and self.valid_to <= self.valid_from:
            raise ValidationError({"valid_to": "Valid-to must be after valid-from."})


class ReportingLine(models.Model):
    """Person-to-person routing line. NEVER used for authorization (ADR-028)."""

    class LineType(models.TextChoices):
        SOLID = "solid", "Solid"
        DOTTED = "dotted", "Dotted"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="reporting_lines")
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.PROTECT, related_name="reporting_lines"
    )
    user = models.ForeignKey(
        "identity.User", on_delete=models.PROTECT, related_name="reporting_lines"
    )
    manager = models.ForeignKey(
        "identity.User", on_delete=models.PROTECT, related_name="reporting_line_reports"
    )
    unit = models.ForeignKey(
        "organizations.OrganizationalUnit",
        on_delete=models.PROTECT,
        related_name="reporting_lines",
        null=True,
        blank=True,
    )
    line_type = models.CharField(max_length=16, choices=LineType.choices, default=LineType.SOLID)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        related_name="reporting_lines_created",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "reporting_lines"
        ordering = ["organization_id", "user_id", "line_type"]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gt=models.F("valid_from")),
                name="reporting_line_valid_range",
            ),
            models.CheckConstraint(
                condition=~Q(manager=models.F("user")),
                name="reporting_line_not_self",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.user_id and self.manager_id and self.user_id == self.manager_id:
            raise ValidationError({"manager": "A user cannot report to themselves."})
        if self.unit_id and self.unit.organization_id != self.organization_id:
            raise ValidationError({"unit": "Unit must belong to the organization."})
        if self.valid_to and self.valid_from and self.valid_to <= self.valid_from:
            raise ValidationError({"valid_to": "Valid-to must be after valid-from."})
