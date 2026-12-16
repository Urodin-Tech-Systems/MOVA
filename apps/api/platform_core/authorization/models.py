from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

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


# ADR-030 adopted decision 8: configurable expiry with a 90-day default and
# maximum unless approved configuration specifies otherwise. The API slice
# may later read configuration; the model enforces the adopted ceiling.
DELEGATION_GRANT_MAX_DURATION = timedelta(days=90)


class DelegationGrant(models.Model):
    """Explicit-subset, time-bounded delegation (ADR-030, D3.3-D3.5).

    D3.4 integrated this model into the evaluator (source authority is
    revalidated at evaluation time); D3.5 adds the lifecycle APIs. The
    source of authority is always a direct ``RoleAssignment`` -- never
    another DelegationGrant -- so re-delegation/chaining is structurally
    impossible (adopted decision 9). The permission subset is explicit
    (through rows); the source role's whole bundle is never implied
    (decision 2). Scope is the source scope or narrower (decision 3),
    enforced in ``clean`` where cross-row checks are needed.

    Lifecycle (D3.5, ADR-030): ``status`` is the coarse state. A grant
    becomes ``active`` only when every required condition holds:
    recipient acceptance is mandatory for every grant, and any grant
    containing a sensitive permission additionally requires Tier-2
    governance approval (``governance_change``). Neither acceptance nor
    governance approval substitutes for the other. The derived display
    state lives in ``delegation_service.derive_lifecycle_state``.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending acceptance"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="delegation_grants"
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="delegation_grants",
        null=True,
        blank=True,
    )
    delegator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="delegation_grants_given",
    )
    delegator_membership = models.ForeignKey(
        TenantMembership,
        on_delete=models.PROTECT,
        related_name="delegation_grants_given",
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="delegation_grants_received",
    )
    recipient_membership = models.ForeignKey(
        TenantMembership,
        on_delete=models.PROTECT,
        related_name="delegation_grants_received",
    )
    source_assignment = models.ForeignKey(
        RoleAssignment, on_delete=models.PROTECT, related_name="delegation_grants"
    )
    scope = models.ForeignKey(
        AccessScope, on_delete=models.PROTECT, related_name="delegation_grants"
    )
    permissions = models.ManyToManyField(
        Permission,
        through="DelegationGrantPermission",
        related_name="delegation_grants",
    )
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.PENDING
    )
    acceptance_required = models.BooleanField(default=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_grants_accepted",
        null=True,
        blank=True,
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    governance_change = models.ForeignKey(
        "authorization.GovernanceChange",
        on_delete=models.SET_NULL,
        related_name="delegation_grants",
        null=True,
        blank=True,
    )
    governance_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_grants_governance_approved",
        null=True,
        blank=True,
    )
    governance_approved_at = models.DateTimeField(null=True, blank=True)
    suspended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_grants_suspended",
        null=True,
        blank=True,
    )
    suspended_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_grants_revoked",
        null=True,
        blank=True,
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    status_reason = models.TextField(blank=True, db_default="")
    effective_from = models.DateTimeField()
    expires_at = models.DateTimeField()
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_grants_created",
        null=True,
        blank=True,
    )
    version = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "delegation_grants"
        ordering = ["tenant_id", "created_at"]
        indexes = [
            models.Index(fields=["tenant", "status"], name="idx_dgrant_tenant_status"),
            models.Index(
                fields=["tenant", "recipient", "status"], name="idx_dgrant_recipient"
            ),
            models.Index(
                fields=["tenant", "delegator", "status"], name="idx_dgrant_delegator"
            ),
            models.Index(
                fields=["tenant", "organization", "status"], name="idx_dgrant_tenant_org"
            ),
            models.Index(fields=["expires_at"], name="idx_dgrant_expires"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(delegator_id=models.F("recipient_id")),
                name="ck_dgrant_no_self_delegation",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=models.F("effective_from")),
                name="ck_dgrant_expiry_after_effective",
            ),
            models.CheckConstraint(
                condition=(
                    Q(accepted_by__isnull=True, accepted_at__isnull=True)
                    | Q(accepted_by__isnull=False, accepted_at__isnull=False)
                ),
                name="ck_dgrant_acceptance_pair",
            ),
            models.CheckConstraint(
                # D3.5: an accepted grant awaiting Tier-2 governance (or its
                # effective window) legitimately stays ``pending`` with
                # acceptance recorded, so D3.3's pending-not-accepted rule
                # is replaced by the stronger rule that ``active`` always
                # requires acceptance when acceptance is required.
                condition=(
                    ~Q(status="active", acceptance_required=True)
                    | Q(accepted_at__isnull=False)
                ),
                name="ck_dgrant_active_requires_acceptance",
            ),
            models.CheckConstraint(
                condition=(
                    Q(governance_approved_by__isnull=True, governance_approved_at__isnull=True)
                    | Q(
                        governance_approved_by__isnull=False,
                        governance_approved_at__isnull=False,
                    )
                ),
                name="ck_dgrant_governance_pair",
            ),
            models.CheckConstraint(
                condition=(
                    Q(suspended_by__isnull=True, suspended_at__isnull=True)
                    | Q(suspended_by__isnull=False, suspended_at__isnull=False)
                ),
                name="ck_dgrant_suspended_pair",
            ),
            models.CheckConstraint(
                condition=(
                    Q(revoked_by__isnull=True, revoked_at__isnull=True)
                    | Q(revoked_by__isnull=False, revoked_at__isnull=False)
                ),
                name="ck_dgrant_revoked_pair",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, list[str]] = {}

        def err(field, msg):
            errors.setdefault(field, []).append(msg)

        if self.tenant_id:
            for field, obj in (
                ("delegator_membership", self.delegator_membership),
                ("recipient_membership", self.recipient_membership),
                ("source_assignment", self.source_assignment),
                ("scope", self.scope),
            ):
                if obj.pk and obj.tenant_id != self.tenant_id:
                    err(field, "Must belong to the grant tenant.")
            if self.organization_id and self.organization.tenant_id != self.tenant_id:
                err("organization", "Organization must belong to the grant tenant.")
        # Identity consistency (decisions 1, 4): no self-delegation,
        # user fields must match their memberships.
        if self.delegator_membership_id and self.delegator_id:
            if self.delegator_membership.user_id != self.delegator_id:
                err("delegator", "Delegator must match delegator membership user.")
        if self.recipient_membership_id and self.recipient_id:
            if self.recipient_membership.user_id != self.recipient_id:
                err("recipient", "Recipient must match recipient membership user.")
        if self.delegator_id and self.recipient_id and self.delegator_id == self.recipient_id:
            err("recipient", "Self-delegation is prohibited.")
        if (
            self.delegator_membership_id
            and self.recipient_membership_id
            and self.delegator_membership_id == self.recipient_membership_id
        ):
            err("recipient_membership", "Self-delegation is prohibited.")
        # Source authority belongs to the delegator (decision 5); FK type
        # (RoleAssignment only) makes chaining structurally impossible.
        if self.source_assignment_id and self.delegator_membership_id:
            if self.source_assignment.membership_id != self.delegator_membership_id:
                err(
                    "source_assignment",
                    "Source assignment must belong to the delegator.",
                )
        # Scope: source scope or narrower, never broader (decision 3).
        if self.scope_id and self.source_assignment_id:
            self._validate_scope_narrower(err)
        # Organization denormalisation must agree with the scope.
        if self.scope_id:
            scope_org = self.scope.organization_id
            if scope_org and self.organization_id != scope_org:
                err("organization", "Grant organization must match scope organization.")
            if not scope_org and self.organization_id:
                err("organization", "Tenant-scoped grant must not name an organization.")
        # Mandatory expiry and effective window (decisions 6, 8).
        if not self.effective_from:
            err("effective_from", "Effective-from is required.")
        if not self.expires_at:
            err("expires_at", "Expiry is mandatory for delegation grants.")
        if self.effective_from and self.expires_at:
            if self.expires_at <= self.effective_from:
                err("expires_at", "Expiry must be after effective-from.")
            elif self.expires_at - self.effective_from > DELEGATION_GRANT_MAX_DURATION:
                err("expires_at", "Delegation duration exceeds the 90-day maximum.")
        if not (self.reason or "").strip():
            err("reason", "A reason/justification is required.")
        # Acceptance consistency (decision 6).
        if bool(self.accepted_by_id) != bool(self.accepted_at):
            err("accepted_at", "accepted_by and accepted_at must be set together.")
        if bool(self.governance_approved_by_id) != bool(self.governance_approved_at):
            err(
                "governance_approved_at",
                "governance_approved_by and governance_approved_at must be set together.",
            )
        if bool(self.suspended_by_id) != bool(self.suspended_at):
            err("suspended_at", "suspended_by and suspended_at must be set together.")
        if bool(self.revoked_by_id) != bool(self.revoked_at):
            err("revoked_at", "revoked_by and revoked_at must be set together.")
        if self.governance_change_id and self.governance_change.tenant_id != self.tenant_id:
            err("governance_change", "Governance change must belong to the grant tenant.")
        if (
            self.status == self.Status.ACTIVE
            and self.acceptance_required
            and not self.accepted_at
        ):
            err("status", "Active grant with mandatory acceptance must be accepted.")
        if errors:
            raise ValidationError(errors)

    def _validate_scope_narrower(self, err) -> None:
        source_scope = self.source_assignment.scope
        scope = self.scope
        if scope.scope_type == AccessScope.ScopeType.SELF:
            err("scope", "Self scope cannot be delegated.")
            return
        if scope.pk == source_scope.pk:
            return
        if source_scope.scope_type == AccessScope.ScopeType.TENANT:
            return  # any non-self scope in the same tenant is narrower
        if source_scope.scope_type == AccessScope.ScopeType.ORGANIZATION:
            if scope.organization_id != source_scope.organization_id:
                err("scope", "Delegated scope must stay within the source organization.")
            return
        if source_scope.scope_type == AccessScope.ScopeType.UNIT:
            if scope.scope_type != AccessScope.ScopeType.UNIT:
                err("scope", "Delegated scope must not be broader than the source unit scope.")
                return
            if scope.organization_id != source_scope.organization_id:
                err("scope", "Delegated scope must stay within the source organization.")
                return
            from platform_core.organizations.structure_service import ancestor_ids

            at = self.effective_from or timezone.now()
            if scope.unit_id == source_scope.unit_id:
                return
            # Delegated unit must be the source unit or a descendant of it:
            # the source unit must appear among the delegated unit's
            # ancestors (ancestor_ids returns string IDs).
            ancestors = ancestor_ids(scope.unit_id, scope.organization_id, at)
            if str(source_scope.unit_id) not in ancestors:
                err(
                    "scope",
                    "Delegated unit must be the source unit or a descendant of it.",
                )
            return
        err("scope", "Source scope type cannot be delegated from.")

    def permission_codes(self) -> list[str]:
        return sorted(
            DelegationGrantPermission.objects.filter(grant=self).values_list(
                "permission__code", flat=True
            )
        )

    @property
    def has_sensitive_permissions(self) -> bool:
        """Tier-2 identifiability (decision 7) without duplicating the
        registry classification onto the row: sensitive codes are read
        from the live Tier-3 registry."""
        from platform_core.authorization.registry import PERMISSIONS

        return any(
            (definition := PERMISSIONS.get(code)) is not None and definition.is_sensitive
            for code in self.permission_codes()
        )

    def validate_permission_subset(self) -> None:
        """Explicit-subset rule (decision 2), enforced at service level
        (M2M rows are not visible to ``clean`` before assignment)."""
        from platform_core.authorization.registry import PERMISSIONS

        codes = self.permission_codes()
        if not codes:
            raise ValidationError(
                {"permissions": "Delegation requires an explicit permission subset."}
            )
        source_codes = set(
            RolePermission.objects.filter(role=self.source_assignment.role).values_list(
                "permission__code", flat=True
            )
        )
        for code in codes:
            definition = PERMISSIONS.get(code)
            if definition is None or definition.is_platform:
                raise ValidationError({"permissions": f"Unknown or platform permission: {code}"})
            if code not in source_codes:
                raise ValidationError(
                    {"permissions": f"Permission not held via source assignment: {code}"}
                )

    def __str__(self) -> str:
        return f"{self.delegator_id}->{self.recipient_id} ({self.status})"


class DelegationGrantPermission(models.Model):
    """One explicit permission in a DelegationGrant subset."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="delegation_grant_permissions"
    )
    grant = models.ForeignKey(
        DelegationGrant, on_delete=models.CASCADE, related_name="grant_permissions"
    )
    permission = models.ForeignKey(
        Permission, on_delete=models.PROTECT, related_name="delegation_grant_permissions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "delegation_grant_permissions"
        ordering = ["grant_id", "permission_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["grant", "permission"], name="uniq_dgrant_permission"
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.grant_id and self.tenant_id != self.grant.tenant_id:
            raise ValidationError({"grant": "Grant must belong to the same tenant."})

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
        DELEGATION_GRANT = "delegation_grant", "Delegation grant"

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


class DelegationConversion(models.Model):
    """D3.6b conversion provenance: separate relationship linking a legacy
    whole-bundle ``Delegation`` to the explicit-subset ``DelegationGrant``
    that replaces it (ADR-030 S0 technical direction).

    This table exists so conversion lifecycle audit events can stay
    *direct* (all ``AuditEvent`` attribution fields NULL): the existing
    XOR constraint ``ck_audit_acting_pair`` (all-NULL direct, or
    ``acting_for`` plus exactly one of legacy/new reference) is preserved
    unchanged, and conversion events link legacy record, resulting grant,
    fingerprint and correlation through this row instead.

    S1 scope: ``prepared`` -> ``linked`` -> ``aborted`` (drifted
    preparations superseded by an attested re-preparation). Activation,
    deadline closure and legacy revocation are later slices; a linked
    grant is held from activation by ``delegation_service`` until then.

    Re-preparation attestation fields (``reprep_attestation_*``) are
    evidence METADATA ONLY: attestor identity, attestation timestamp and
    the SHA-256 of the exact prepared snapshot payload. This system
    produces and verifies NO cryptographic signature; field names and
    docs must never claim otherwise.
    """

    class Status(models.TextChoices):
        PREPARED = "prepared", "Prepared"
        LINKED = "linked", "Linked to grant"
        ABORTED = "aborted", "Aborted (superseded)"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="delegation_conversions"
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="delegation_conversions",
        null=True,
        blank=True,
    )
    legacy_delegation = models.ForeignKey(
        Delegation, on_delete=models.PROTECT, related_name="conversion_records"
    )
    resulting_grant = models.ForeignKey(
        DelegationGrant,
        on_delete=models.PROTECT,
        related_name="conversion_record",
        null=True,
        blank=True,
    )
    source_assignment = models.ForeignKey(
        RoleAssignment,
        on_delete=models.PROTECT,
        related_name="delegation_conversions",
        null=True,
        blank=True,
    )
    scope = models.ForeignKey(
        AccessScope,
        on_delete=models.PROTECT,
        related_name="delegation_conversions",
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.PREPARED)
    classification = models.CharField(max_length=48)
    conversion_blockers = models.JSONField(default=list, blank=True)
    fingerprint = models.CharField(max_length=64)
    fingerprint_payload = models.JSONField(default=dict, blank=True)
    permission_codes = models.JSONField(default=list, blank=True)
    prepared_snapshot = models.JSONField(default=dict, blank=True)
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="delegation_conversions_prepared",
    )
    reprep_attestation_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="delegation_conversions_attested",
        null=True,
        blank=True,
    )
    reprep_attested_at = models.DateTimeField(null=True, blank=True)
    reprep_snapshot_sha256 = models.CharField(max_length=64, blank=True, db_default="")
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="delegation_conversions_linked",
        null=True,
        blank=True,
    )
    linked_at = models.DateTimeField(null=True, blank=True)
    correlation_id = models.CharField(max_length=128, blank=True, db_default="")
    status_reason = models.TextField(blank=True, db_default="")
    version = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "delegation_conversions"
        ordering = ["tenant_id", "created_at"]
        indexes = [
            models.Index(fields=["tenant", "status"], name="idx_dconv_tenant_status"),
            models.Index(
                fields=["tenant", "legacy_delegation", "status"],
                name="idx_dconv_legacy_status",
            ),
            models.Index(
                fields=["tenant", "organization", "status"],
                name="idx_dconv_tenant_org",
            ),
        ]
        constraints = [
            # Exactly one active (prepared/linked) conversion per legacy
            # record. ABORTED rows are outside the partial index, so
            # unlimited aborted history is preserved (R11).
            models.UniqueConstraint(
                fields=["legacy_delegation"],
                condition=Q(status__in=["prepared", "linked"]),
                name="uniq_active_conversion_per_legacy",
            ),
            # A grant can be the result of at most one conversion.
            models.UniqueConstraint(
                fields=["resulting_grant"],
                condition=Q(resulting_grant__isnull=False),
                name="uniq_conversion_per_grant",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="prepared", resulting_grant__isnull=True)
                    | Q(status="linked", resulting_grant__isnull=False)
                    | Q(status="aborted")
                ),
                name="ck_dconv_status_grant_pair",
            ),
            models.CheckConstraint(
                condition=Q(fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="ck_dconv_fingerprint_format",
            ),
            # Attestation is all-or-nothing metadata (see class docstring).
            models.CheckConstraint(
                condition=(
                    Q(
                        reprep_attestation_by__isnull=True,
                        reprep_attested_at__isnull=True,
                        reprep_snapshot_sha256="",
                    )
                    | Q(
                        reprep_attestation_by__isnull=False,
                        reprep_attested_at__isnull=False,
                        reprep_snapshot_sha256__regex=r"^[0-9a-f]{64}$",
                    )
                ),
                name="ck_dconv_attestation_complete",
            ),
            models.CheckConstraint(
                condition=(
                    Q(reprep_attestation_by__isnull=True)
                    | ~Q(reprep_attestation_by=models.F("prepared_by"))
                ),
                name="ck_dconv_attestor_not_preparer",
            ),
            models.CheckConstraint(
                condition=(
                    Q(linked_by__isnull=True, linked_at__isnull=True)
                    | Q(linked_by__isnull=False, linked_at__isnull=False)
                ),
                name="ck_dconv_linked_pair",
            ),
        ]

    def clean(self) -> None:
        # NOTE: cross-row tenant consistency below is service-level
        # validation (full_clean is called by conversion_service before
        # every write). It is NOT a single-table database constraint;
        # the database-enforced invariants are the Meta constraints
        # above plus FORCE RLS.
        super().clean()
        errors: dict[str, list[str]] = {}

        def err(field, msg):
            errors.setdefault(field, []).append(msg)

        if self.tenant_id:
            for field, obj in (
                ("legacy_delegation", self.legacy_delegation),
                ("resulting_grant", self.resulting_grant),
                ("source_assignment", self.source_assignment),
                ("scope", self.scope),
            ):
                if obj is not None and obj.pk and obj.tenant_id != self.tenant_id:
                    err(field, "Must belong to the conversion tenant.")
            if self.organization_id and self.organization.tenant_id != self.tenant_id:
                err("organization", "Organization must belong to the conversion tenant.")
        if self.organization_id and self.resulting_grant_id:
            if self.resulting_grant.organization_id != self.organization_id:
                err("resulting_grant", "Grant organization must match conversion organization.")
        if self.organization_id and self.source_assignment_id and self.source_assignment.scope_id:
            if self.source_assignment.scope.organization_id != self.organization_id:
                err(
                    "source_assignment",
                    "Source scope organization must match conversion organization.",
                )
        if self.status == self.Status.PREPARED and self.resulting_grant_id:
            err("resulting_grant", "Prepared conversion must not name a grant yet.")
        if self.status == self.Status.LINKED and not self.resulting_grant_id:
            err("resulting_grant", "Linked conversion must name its grant.")
        # NOTE: reprep_snapshot_sha256 uses db_default, so on an unsaved
        # instance it holds a DatabaseDefault sentinel (truthy, not a str).
        attestation_parts = [
            bool(self.reprep_attestation_by_id),
            bool(self.reprep_attested_at),
            isinstance(self.reprep_snapshot_sha256, str)
            and bool(self.reprep_snapshot_sha256),
        ]
        if any(attestation_parts) and not all(attestation_parts):
            err(
                "reprep_attestation_by",
                "Attestation user, timestamp and snapshot hash must be set together.",
            )
        if self.reprep_attestation_by_id and self.reprep_attestation_by_id == self.prepared_by_id:
            err("reprep_attestation_by", "Attestor must differ from the preparer.")
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"conversion:{self.legacy_delegation_id} ({self.status})"
