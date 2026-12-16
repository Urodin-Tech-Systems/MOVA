"""PostgreSQL FORCE RLS for governance_changes (D2, ADR-034).

Same tenant/organization pattern as roles/access_scopes (0003): unit-level
RLS is NOT introduced (ADR-029 defers it); unit-scope rows carry a
denormalised organization_id so the existing policies apply unchanged.
"""

from django.db import migrations

FORWARD_SQL = [
    # Re-assert FORCE on access_scopes: the reverse of this migration
    # (below) relaxes it to NO FORCE so 0006's reverse cleanup can delete
    # unit scopes as schema owner despite no tenant context.
    "ALTER TABLE access_scopes FORCE ROW LEVEL SECURITY;",
    "ALTER TABLE governance_changes ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE governance_changes FORCE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS governance_changes_isolation ON governance_changes;",
    """
    CREATE POLICY governance_changes_isolation ON governance_changes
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
                || 'governance_changes TO mova_app';
        END IF;
    END
    $$;
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS governance_changes_isolation ON governance_changes;",
    "ALTER TABLE governance_changes DISABLE ROW LEVEL SECURITY;",
    "ALTER TABLE access_scopes NO FORCE ROW LEVEL SECURITY;",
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
        ("authorization", "0006_governancechange_and_more"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
