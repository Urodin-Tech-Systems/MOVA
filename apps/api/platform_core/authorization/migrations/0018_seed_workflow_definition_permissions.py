"""D4.1: seed workflow.definition permissions; grant to system owner/admin.

Only the two D4 action codes are added (ADR-032/D4.1). Management is sensitive
(Tier-2 publication is enforced by later D4.4 governance integration); the read
code is a non-sensitive read permission. The seed is idempotent and limited to
platform system roles in each existing tenant, following the D1 permission
migration pattern (FORCE RLS temporarily relaxed for the schema-owner
migration transaction and restored in ``finally``).
"""

from django.db import migrations

FORCE_TABLES = ["roles", "role_permissions"]
SYSTEM_ROLE_CODES = ("owner", "admin")
NEW_PERMISSIONS = [
    ("workflow.definition.read", "Read workflow definitions", False, "read"),
    ("workflow.definition.manage", "Manage workflow definitions", True, "none"),
]


def _set_force(schema_editor, force):
    if schema_editor.connection.vendor != "postgresql":
        return
    action = "FORCE" if force else "NO FORCE"
    for table in FORCE_TABLES:
        schema_editor.execute(f"ALTER TABLE {table} {action} ROW LEVEL SECURITY;")


def _flush(schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE;")


def seed_permissions(apps, schema_editor):
    Permission = apps.get_model("authorization", "Permission")
    Role = apps.get_model("authorization", "Role")
    RolePermission = apps.get_model("authorization", "RolePermission")
    alias = schema_editor.connection.alias
    perms = {}
    for code, name, sensitive, inheritance in NEW_PERMISSIONS:
        perms[code], _ = Permission.objects.using(alias).update_or_create(
            code=code,
            defaults={
                "module": "workflow",
                "name": name,
                "description": "",
                "is_sensitive": sensitive,
                "inheritance": inheritance,
            },
        )
    _set_force(schema_editor, False)
    try:
        for role in Role.objects.using(alias).filter(
            code__in=SYSTEM_ROLE_CODES, is_system=True, organization__isnull=True
        ):
            for perm in perms.values():
                RolePermission.objects.using(alias).get_or_create(
                    tenant_id=role.tenant_id, role=role, permission=perm
                )
    finally:
        _flush(schema_editor)
        _set_force(schema_editor, True)


def unseed_permissions(apps, schema_editor):
    Permission = apps.get_model("authorization", "Permission")
    RolePermission = apps.get_model("authorization", "RolePermission")
    alias = schema_editor.connection.alias
    codes = [c for c, _n, _s, _i in NEW_PERMISSIONS]
    _set_force(schema_editor, False)
    try:
        RolePermission.objects.using(alias).filter(permission__code__in=codes).delete()
    finally:
        _flush(schema_editor)
        _set_force(schema_editor, True)
    Permission.objects.using(alias).filter(code__in=codes).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0017_conversion_legacy_revocation_evidence"),
    ]
    operations = [
        migrations.RunPython(seed_permissions, unseed_permissions),
    ]
