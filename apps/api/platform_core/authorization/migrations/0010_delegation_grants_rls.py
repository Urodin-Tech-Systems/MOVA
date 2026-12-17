"""PostgreSQL FORCE RLS for delegation_grants (D3.3, ADR-030).

Same tenant/organization pattern as governance_changes (0007):
delegation_grants rows require tenant context and, when organization-bound,
matching organization context. The permission through-table follows the
role_permissions precedent (tenant-only policy). Unit-level RLS is NOT
introduced (ADR-029 defers it); unit scopes carry a denormalised
organization_id on access_scopes.
"""

from django.db import migrations

FORWARD_SQL = [
    "ALTER TABLE delegation_grants ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE delegation_grants FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS delegation_grants_isolation ON delegation_grants;",
    """
    CREATE POLICY delegation_grants_isolation ON delegation_grants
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
    "ALTER TABLE delegation_grant_permissions ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE delegation_grant_permissions FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS delegation_grant_permissions_isolation ON delegation_grant_permissions;",
    """
    CREATE POLICY delegation_grant_permissions_isolation ON delegation_grant_permissions
        USING (tenant_id = mova_current_tenant())
        WITH CHECK (tenant_id = mova_current_tenant());
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'delegation_grants TO mova_app';
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'delegation_grant_permissions TO mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS delegation_grants_isolation ON delegation_grants;",
    "ALTER TABLE delegation_grants DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS delegation_grant_permissions_isolation ON delegation_grant_permissions;",
    "ALTER TABLE delegation_grant_permissions DISABLE ROW LEVEL SECURITY;",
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
        ("authorization", "0009_delegationgrant"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
