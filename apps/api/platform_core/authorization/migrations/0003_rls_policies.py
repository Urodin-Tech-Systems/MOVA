"""PostgreSQL RLS for authorization tables.

Role and scope rows are tenant-isolated and, where organization-bound, require
the active organization context. Permission and platform-admin tables are
platform-global and read-only for the runtime role.
"""
from django.db import migrations

FORWARD_SQL = [
    "ALTER TABLE access_scopes ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE access_scopes FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS access_scopes_isolation ON access_scopes;",
    """
    CREATE POLICY access_scopes_isolation ON access_scopes
        USING (
            tenant_id = mova_current_tenant()
            AND (
                organization_id IS NULL
                OR organization_id = mova_current_organization()
            )
        )
        WITH CHECK (
            tenant_id = mova_current_tenant()
            AND (
                organization_id IS NULL
                OR organization_id = mova_current_organization()
            )
        );
    """,
    "ALTER TABLE roles ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE roles FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS roles_isolation ON roles;",
    """
    CREATE POLICY roles_isolation ON roles
        USING (
            tenant_id = mova_current_tenant()
            AND (
                organization_id IS NULL
                OR organization_id = mova_current_organization()
            )
        )
        WITH CHECK (
            tenant_id = mova_current_tenant()
            AND (
                organization_id IS NULL
                OR organization_id = mova_current_organization()
            )
        );
    """,
    "ALTER TABLE role_permissions ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE role_permissions FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS role_permissions_isolation ON role_permissions;",
    """
    CREATE POLICY role_permissions_isolation ON role_permissions
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    "ALTER TABLE role_assignments ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE role_assignments FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS role_assignments_isolation ON role_assignments;",
    """
    CREATE POLICY role_assignments_isolation ON role_assignments
        USING (
            tenant_id = mova_current_tenant()
            AND EXISTS (
                SELECT 1 FROM access_scopes scope
                WHERE scope.id = role_assignments.scope_id
                  AND (
                      scope.organization_id IS NULL
                      OR scope.organization_id = mova_current_organization()
                  )
            )
        )
        WITH CHECK (
            tenant_id = mova_current_tenant()
            AND EXISTS (
                SELECT 1 FROM access_scopes scope
                WHERE scope.id = role_assignments.scope_id
                  AND (
                      scope.organization_id IS NULL
                      OR scope.organization_id = mova_current_organization()
                  )
            )
        );
    """,
    "ALTER TABLE delegations ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE delegations FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS delegations_isolation ON delegations;",
    """
    CREATE POLICY delegations_isolation ON delegations
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
            EXECUTE 'GRANT SELECT ON TABLE permissions TO mova_app';
            EXECUTE 'REVOKE INSERT, UPDATE, DELETE ON TABLE permissions FROM mova_app';
            EXECUTE 'GRANT SELECT ON TABLE platform_admin_assignments TO mova_app';
            EXECUTE 'REVOKE INSERT, UPDATE, DELETE ON TABLE platform_admin_assignments FROM mova_app';
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'access_scopes, roles, role_permissions, role_assignments, delegations '
                || 'TO mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS delegations_isolation ON delegations;",
    "ALTER TABLE delegations DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS role_assignments_isolation ON role_assignments;",
    "ALTER TABLE role_assignments DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS role_permissions_isolation ON role_permissions;",
    "ALTER TABLE role_permissions DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS roles_isolation ON roles;",
    "ALTER TABLE roles DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS access_scopes_isolation ON access_scopes;",
    "ALTER TABLE access_scopes DISABLE ROW LEVEL SECURITY;",
]


def enable_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in FORWARD_SQL:
        schema_editor.execute(statement)


def disable_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in REVERSE_SQL:
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0002_seed_legacy_roles"),
        ("tenants", "0003_organization_context"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
