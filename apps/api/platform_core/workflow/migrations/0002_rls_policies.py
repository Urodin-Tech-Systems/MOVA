"""PostgreSQL FORCE RLS for workflow definition tables (D4.1, ADR-032).

Both tables are organisation-scoped: rows require matching tenant and
organization context. Missing tenant or organization context fails closed
(``mova_current_organization()`` returns NULL, so equality is never true).
"""
from django.db import migrations

FORWARD_SQL = [
    "ALTER TABLE workflow_definitions ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE workflow_definitions FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS workflow_definitions_isolation ON workflow_definitions;",
    """
    CREATE POLICY workflow_definitions_isolation ON workflow_definitions
        USING (
            tenant_id = mova_current_tenant()
            AND organization_id = mova_current_organization()
        )
        WITH CHECK (
            tenant_id = mova_current_tenant()
            AND organization_id = mova_current_organization()
        );
    """,
    "ALTER TABLE workflow_versions ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE workflow_versions FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS workflow_versions_isolation ON workflow_versions;",
    """
    CREATE POLICY workflow_versions_isolation ON workflow_versions
        USING (
            tenant_id = mova_current_tenant()
            AND organization_id = mova_current_organization()
        )
        WITH CHECK (
            tenant_id = mova_current_tenant()
            AND organization_id = mova_current_organization()
        );
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'workflow_definitions, workflow_versions TO mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS workflow_versions_isolation ON workflow_versions;",
    "ALTER TABLE workflow_versions DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS workflow_definitions_isolation ON workflow_definitions;",
    "ALTER TABLE workflow_definitions DISABLE ROW LEVEL SECURITY;",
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
        ("workflow", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
