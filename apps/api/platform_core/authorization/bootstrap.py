"""Idempotent authorization bootstrap for development, migrations and tests."""

from __future__ import annotations

from platform_core.authorization.models import (
    AccessScope,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
)
from platform_core.authorization.registry import PERMISSIONS, SYSTEM_ROLES, classify_inheritance


def ensure_permission_catalogue(*, using: str = "default") -> None:
    for code, definition in PERMISSIONS.items():
        Permission.objects.using(using).update_or_create(
            code=code,
            defaults={
                "module": definition.module,
                "name": definition.name,
                "description": definition.description,
                "is_sensitive": definition.is_sensitive,
                "inheritance": classify_inheritance(definition),
            },
        )


def ensure_system_roles(tenant, *, using: str = "default") -> dict[str, Role]:
    ensure_permission_catalogue(using=using)
    roles: dict[str, Role] = {}
    for code, (name, description, permission_codes) in SYSTEM_ROLES.items():
        role, _ = Role.objects.using(using).get_or_create(
            tenant=tenant,
            organization=None,
            code=code,
            defaults={
                "name": name,
                "description": description,
                "is_system": True,
            },
        )
        roles[code] = role
        for permission_code in permission_codes:
            permission = Permission.objects.using(using).get(code=permission_code)
            RolePermission.objects.using(using).get_or_create(
                tenant=tenant, role=role, permission=permission
            )
    return roles


def role_for_code(tenant, code: str, *, using: str = "default") -> Role:
    role = Role.objects.using(using).filter(tenant=tenant, organization=None, code=code).first()
    if role is not None:
        return role
    system = SYSTEM_ROLES.get(code)
    if system:
        roles = ensure_system_roles(tenant, using=using)
        return roles[code]
    return Role.objects.using(using).create(
        tenant=tenant,
        code=code,
        name=code.replace("_", " ").title(),
        description="Legacy role migrated from free-text membership role.",
    )


def ensure_scope(
    tenant,
    scope_type: str,
    organization=None,
    *,
    label: str = "",
    unit=None,
    using: str = "default",
) -> AccessScope:
    if unit is not None:
        # D2 unit scope: organization is denormalised from the unit.
        scope_type = AccessScope.ScopeType.UNIT
        organization = unit.organization
        existing = (
            AccessScope.objects.using(using)
            .filter(tenant=tenant, scope_type=scope_type, unit=unit)
            .first()
        )
        if existing is not None:
            return existing
        return AccessScope.objects.using(using).create(
            tenant=tenant,
            scope_type=scope_type,
            organization=organization,
            unit=unit,
            label=label or f"unit:{unit.code}",
        )
    scope = (
        AccessScope.objects.using(using)
        .filter(tenant=tenant, scope_type=scope_type, organization=organization, unit__isnull=True)
        .first()
    )
    if scope is not None:
        return scope
    return AccessScope.objects.using(using).create(
        tenant=tenant,
        scope_type=scope_type,
        organization=organization,
        label=label,
    )


def ensure_assignment(
    tenant,
    membership,
    role: Role,
    *,
    scope_type: str,
    organization=None,
    unit=None,
    source: str = "seed",
    assigned_by=None,
    using: str = "default",
) -> RoleAssignment:
    scope = ensure_scope(
        tenant,
        scope_type,
        organization,
        label=f"{scope_type}:{organization.code if organization else tenant.slug}",
        unit=unit,
        using=using,
    )
    assignment = (
        RoleAssignment.objects.using(using)
        .filter(
            tenant=tenant,
            membership=membership,
            role=role,
            scope=scope,
            status=RoleAssignment.Status.ACTIVE,
        )
        .first()
    )
    if assignment is not None:
        return assignment
    return RoleAssignment.objects.using(using).create(
        tenant=tenant,
        membership=membership,
        role=role,
        scope=scope,
        status=RoleAssignment.Status.ACTIVE,
        source=source,
        assigned_by=assigned_by,
    )
