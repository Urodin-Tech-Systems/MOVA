"""Stable action-code and system-role definitions for Increment 1.1."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PermissionDefinition:
    code: str
    module: str
    name: str
    description: str = ""
    requires_organization: bool = False
    is_platform: bool = False
    is_sensitive: bool = False
    inheritance: str | None = None  # Tier-3 classification (ADR-029/034)

    def __post_init__(self) -> None:
        if self.inheritance is None:
            object.__setattr__(self, "inheritance", classify_inheritance(self))

    @property
    def is_read_only(self) -> bool:
        return self.code.endswith(".read")


def classify_inheritance(definition: PermissionDefinition) -> str:
    """Tier-3 inheritance policy (ADR-029; PO decision 2026-12-14).

    Sensitive -> ``none``; non-sensitive read -> ``read``; other
    non-sensitive -> ``manage``. ``manage`` permits descendant inheritance
    for manage-class codes only; it does not grant distinct read codes.
    Organisation administrators can never edit this classification.
    """
    if definition.is_sensitive or definition.is_platform:
        return "none"
    if definition.code.endswith(".read"):
        return "read"
    return "manage"


PERMISSIONS: dict[str, PermissionDefinition] = {
    item.code: item
    for item in [
        PermissionDefinition("tenant.read", "tenant", "Read tenant"),
        PermissionDefinition(
            "organization.read",
            "organization",
            "Read organization",
            requires_organization=True,
        ),
        PermissionDefinition(
            "organization.update",
            "organization",
            "Update organization profile",
            requires_organization=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "organization.site.read",
            "organization",
            "Read sites",
            requires_organization=True,
        ),
        PermissionDefinition(
            "organization.site.create",
            "organization",
            "Create sites",
            requires_organization=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "organization.structure.read",
            "organization",
            "Read organizational structure",
            requires_organization=True,
        ),
        PermissionDefinition(
            "organization.structure.manage",
            "organization",
            "Manage organizational structure",
            requires_organization=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "organization.unit_assignment.read",
            "organization",
            "Read unit assignments",
            requires_organization=True,
        ),
        PermissionDefinition(
            "organization.unit_assignment.manage",
            "organization",
            "Manage unit assignments",
            requires_organization=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "organization.membership.read",
            "organization",
            "Read organization memberships",
            requires_organization=True,
        ),
        PermissionDefinition("authorization.role.read", "authorization", "Read roles"),
        PermissionDefinition(
            "authorization.role.manage", "authorization", "Manage roles", is_sensitive=True
        ),
        PermissionDefinition(
            "authorization.assignment.read",
            "authorization",
            "Read role assignments",
        ),
        PermissionDefinition(
            "authorization.assignment.manage",
            "authorization",
            "Manage role assignments",
            is_sensitive=True,
        ),
        PermissionDefinition("authorization.delegation.read", "authorization", "Read delegations"),
        PermissionDefinition(
            "authorization.delegation.manage",
            "authorization",
            "Manage delegations",
            is_sensitive=True,
        ),
        PermissionDefinition(
            "authorization.permission.read", "authorization", "Read permission catalogue"
        ),
        PermissionDefinition(
            "workflow.definition.read",
            "workflow",
            "Read workflow definitions",
            requires_organization=True,
        ),
        PermissionDefinition(
            "workflow.definition.manage",
            "workflow",
            "Manage workflow definitions",
            requires_organization=True,
            is_sensitive=True,
        ),
        PermissionDefinition("audit.read", "audit", "Read audit events", is_sensitive=True),
        PermissionDefinition(
            "platform.tenant.manage",
            "platform",
            "Manage tenants",
            is_platform=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "platform.entitlement.manage",
            "platform",
            "Manage entitlements",
            is_platform=True,
            is_sensitive=True,
        ),
        PermissionDefinition(
            "platform.support.access",
            "platform",
            "Platform support access",
            is_platform=True,
            is_sensitive=True,
        ),
    ]
}

TENANT_PERMISSION_CODES = tuple(
    code for code, definition in PERMISSIONS.items() if not definition.is_platform
)
PLATFORM_PERMISSION_CODES = tuple(
    code for code, definition in PERMISSIONS.items() if definition.is_platform
)
READ_PERMISSION_CODES = tuple(
    code for code, definition in PERMISSIONS.items() if definition.is_read_only
)

SYSTEM_ROLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "owner": (
        "Owner",
        "Full tenant administration, excluding platform-level actions.",
        TENANT_PERMISSION_CODES,
    ),
    "admin": (
        "Administrator",
        "Tenant administration, excluding platform-level actions.",
        TENANT_PERMISSION_CODES,
    ),
    "member": (
        "Member",
        "Read-only tenant access.",
        READ_PERMISSION_CODES,
    ),
}

LEGACY_ROLE_CODES = {"owner": "owner", "admin": "admin", "member": "member"}


def get_permission(code: str) -> PermissionDefinition | None:
    return PERMISSIONS.get(code)


def normalize_legacy_role(role: str) -> str:
    normalized = (role or "").strip().lower()
    return LEGACY_ROLE_CODES.get(normalized, normalized or "member")
