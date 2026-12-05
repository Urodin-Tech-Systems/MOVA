"""Seed permissions, system roles and legacy membership assignments.

The migration role is NOSUPERUSER NOBYPASSRLS and the membership tables are
FORCE RLS. Reading legacy memberships therefore requires temporarily disabling
FORCE RLS for the migration transaction, then restoring it in `finally`.
"""
from django.db import migrations

from platform_core.authorization.registry import (
    PERMISSIONS,
    SYSTEM_ROLES,
    normalize_legacy_role,
)

FORCE_TABLES = [
    "tenants",
    "tenant_memberships",
    "organization_memberships",
]


def _set_force(schema_editor, force: bool) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    action = "FORCE" if force else "NO FORCE"
    for table in FORCE_TABLES:
        schema_editor.execute(f"ALTER TABLE {table} {action} ROW LEVEL SECURITY;")


def _scope(scope_model, *, tenant_id, scope_type, organization_id, label):
    scope = scope_model.objects.filter(
        tenant_id=tenant_id,
        scope_type=scope_type,
        organization_id=organization_id,
    ).first()
    if scope is not None:
        return scope
    return scope_model.objects.create(
        tenant_id=tenant_id,
        scope_type=scope_type,
        organization_id=organization_id,
        label=label,
    )


def seed_authorization(apps, schema_editor):
    Permission = apps.get_model("authorization", "Permission")
    Role = apps.get_model("authorization", "Role")
    RolePermission = apps.get_model("authorization", "RolePermission")
    AccessScope = apps.get_model("authorization", "AccessScope")
    RoleAssignment = apps.get_model("authorization", "RoleAssignment")
    TenantMembership = apps.get_model("identity", "TenantMembership")
    OrganizationMembership = apps.get_model("identity", "OrganizationMembership")
    alias = schema_editor.connection.alias

    _set_force(schema_editor, False)
    try:
        for code, definition in PERMISSIONS.items():
            Permission.objects.using(alias).update_or_create(
                code=code,
                defaults={
                    "module": definition.module,
                    "name": definition.name,
                    "description": definition.description,
                    "is_sensitive": definition.is_sensitive,
                },
            )

        role_cache = {}

        def role_for(tenant_id, code):
            key = (str(tenant_id), code)
            if key in role_cache:
                return role_cache[key]
            name, description, permission_codes = SYSTEM_ROLES.get(
                code,
                (
                    code.replace("_", " ").title(),
                    "Legacy role migrated from free-text membership role.",
                    (),
                ),
            )
            role, _ = Role.objects.using(alias).get_or_create(
                tenant_id=tenant_id,
                organization_id=None,
                code=code,
                defaults={
                    "name": name,
                    "description": description,
                    "is_system": code in SYSTEM_ROLES,
                },
            )
            for permission_code in permission_codes:
                permission = Permission.objects.using(alias).get(code=permission_code)
                RolePermission.objects.using(alias).get_or_create(
                    tenant_id=tenant_id, role=role, permission=permission
                )
            role_cache[key] = role
            return role

        tenant_ids = (
            TenantMembership.objects.using(alias)
            .values_list("tenant_id", flat=True)
            .distinct()
        )
        for tenant_id in tenant_ids:
            memberships = TenantMembership.objects.using(alias).filter(
                tenant_id=tenant_id
            )
            for membership in memberships:
                code = normalize_legacy_role(membership.role)
                role = role_for(tenant_id, code)
                scope = _scope(
                    AccessScope,
                    tenant_id=tenant_id,
                    scope_type="tenant",
                    organization_id=None,
                    label=f"tenant:{tenant_id}",
                )
                if not RoleAssignment.objects.using(alias).filter(
                    tenant_id=tenant_id,
                    membership_id=membership.id,
                    role_id=role.id,
                    scope_id=scope.id,
                    status="active",
                ).exists():
                    RoleAssignment.objects.using(alias).create(
                        tenant_id=tenant_id,
                        membership_id=membership.id,
                        role_id=role.id,
                        scope_id=scope.id,
                        status="active",
                        source="legacy_migration",
                    )

            organization_memberships = OrganizationMembership.objects.using(alias).filter(
                tenant_id=tenant_id
            )
            for membership in organization_memberships:
                tenant_membership = (
                    TenantMembership.objects.using(alias)
                    .filter(tenant_id=tenant_id, user_id=membership.user_id)
                    .first()
                )
                if tenant_membership is None:
                    continue
                code = normalize_legacy_role(membership.role)
                role = role_for(tenant_id, code)
                scope = _scope(
                    AccessScope,
                    tenant_id=tenant_id,
                    scope_type="organization",
                    organization_id=membership.organization_id,
                    label=f"organization:{membership.organization_id}",
                )
                if not RoleAssignment.objects.using(alias).filter(
                    tenant_id=tenant_id,
                    membership_id=tenant_membership.id,
                    role_id=role.id,
                    scope_id=scope.id,
                    status="active",
                ).exists():
                    RoleAssignment.objects.using(alias).create(
                        tenant_id=tenant_id,
                        membership_id=tenant_membership.id,
                        role_id=role.id,
                        scope_id=scope.id,
                        status="active",
                        source="legacy_migration",
                    )
    finally:
        _set_force(schema_editor, True)


def unseed_authorization(apps, schema_editor):
    RoleAssignment = apps.get_model("authorization", "RoleAssignment")
    AccessScope = apps.get_model("authorization", "AccessScope")
    alias = schema_editor.connection.alias

    legacy = list(
        RoleAssignment.objects.using(alias).filter(source="legacy_migration")
    )
    scope_ids = {item.scope_id for item in legacy}
    RoleAssignment.objects.using(alias).filter(source="legacy_migration").delete()
    for scope_id in scope_ids:
        if not RoleAssignment.objects.using(alias).filter(scope_id=scope_id).exists():
            AccessScope.objects.using(alias).filter(id=scope_id).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_authorization, unseed_authorization),
    ]
