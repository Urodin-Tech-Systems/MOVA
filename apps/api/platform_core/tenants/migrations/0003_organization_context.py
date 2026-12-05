"""Add the transaction-local organization context used by authorization RLS."""
from django.db import migrations

FORWARD_SQL = """
CREATE OR REPLACE FUNCTION mova_current_organization() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.current_organization', true), '')::uuid
$$;
"""

REVERSE_SQL = "DROP FUNCTION IF EXISTS mova_current_organization();"


def add_function(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(FORWARD_SQL)


def remove_function(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("tenants", "0002_rls_foundation"),
    ]

    operations = [
        migrations.RunPython(add_function, remove_function),
    ]
