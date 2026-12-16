"""PostgreSQL FORCE RLS for delegation_conversions (D3.6b S1, ADR-030).

Same tenant/organization pattern as delegation_grants (0010):
rows require tenant context and, when organization-bound, matching
organization context. Tenant-scoped (organization NULL) rows are
visible in tenant-only contexts; organization-bound rows are not.
"""

from django.db import migrations

FORWARD_SQL = [
    "ALTER TABLE delegation_conversions ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE delegation_conversions FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS delegation_conversions_isolation ON delegation_conversions;",
    """
    CREATE POLICY delegation_conversions_isolation ON delegation_conversions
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
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mova_app') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE '
                || 'delegation_conversions TO mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS delegation_conversions_isolation ON delegation_conversions;",
    "ALTER TABLE delegation_conversions DISABLE ROW LEVEL SECURITY;",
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
        ("authorization", "0012_delegationconversion"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
