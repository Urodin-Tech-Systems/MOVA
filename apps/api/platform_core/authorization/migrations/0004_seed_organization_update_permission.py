"""Slice C: seed organization.update and grant it to system owner/admin roles.

Idempotent and limited to platform system roles (is_system, codes owner/admin)
in each tenant; custom roles and member roles are untouched. Roles and
role_permissions are FORCE RLS, so the migration runs as the schema owner
with FORCE temporarily disabled for those tables and restored afterwards,
matching authorization.0002. Rollback removes only the grants created here
and the permission row.
"""
from django.db import migrations

FORCE_TABLES = ["roles", "role_permissions"]
SYSTEM_ROLE_CODES = ("owner", "admin")


def _set_force(schema_editor, force: bool) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    action = "FORCE" if force else "NO FORCE"
    for table in FORCE_TABLES:
        schema_editor.execute(f"ALTER TABLE {table} {action} ROW LEVEL SECURITY;")


def _flush_pending_triggers(schema_editor) -> None:
    # PostgreSQL cannot ALTER a table with pending deferred FK trigger
    # events (raised when restoring FORCE after inserting role_permissions
    # in the same transaction). Flushing them now keeps the migration
    # atomic; the checks themselves are unchanged.
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE;")


def seed_organization_update(apps, schema_editor):
    Permission = apps.get_model("authorization", "Permission")
    Role = apps.get_model("authorization", "Role")
    RolePermission = apps.get_model("authorization", "RolePermission")
    alias = schema_editor.connection.alias

    permission, _ = Permission.objects.using(alias).update_or_create(
        code="organization.update",
        defaults={
            "module": "organization",
            "name": "Update organization profile",
            "description": "",
            "is_sensitive": True,
        },
    )

    _set_force(schema_editor, False)
    try:
        roles = Role.objects.using(alias).filter(
            code__in=SYSTEM_ROLE_CODES, is_system=True, organization__isnull=True
        )
        for role in roles:
            RolePermission.objects.using(alias).get_or_create(
                tenant_id=role.tenant_id, role=role, permission=permission
            )
    finally:
        _flush_pending_triggers(schema_editor)
        _set_force(schema_editor, True)


def unseed_organization_update(apps, schema_editor):
    Permission = apps.get_model("authorization", "Permission")
    RolePermission = apps.get_model("authorization", "RolePermission")
    alias = schema_editor.connection.alias

    _set_force(schema_editor, False)
    try:
        RolePermission.objects.using(alias).filter(
            permission__code="organization.update"
        ).delete()
    finally:
        _flush_pending_triggers(schema_editor)
        _set_force(schema_editor, True)
    Permission.objects.using(alias).filter(code="organization.update").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0003_rls_policies"),
    ]

    operations = [
        migrations.RunPython(seed_organization_update, unseed_organization_update),
    ]
