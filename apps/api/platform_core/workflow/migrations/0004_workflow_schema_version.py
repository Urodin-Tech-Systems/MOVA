"""Add explicit workflow configuration schema version storage (D4.2).

``schema_version`` is a nullable, derived storage column for compatibility with
D4.1 rows: existing rows are backfilled from their JSON configuration when it
contains a positive integer ``schema_version``. Validated, published and active
versions must carry an explicit schema version. Full semantic validation stays
in the deterministic application validator; this migration only adds durable
storage, database consistency constraints and a PostgreSQL immutability guard.
"""
from django.db import migrations, models


def _set_force(schema_editor, force):
    if schema_editor.connection.vendor != "postgresql":
        return
    action = "FORCE" if force else "NO FORCE"
    schema_editor.execute(
        f"ALTER TABLE workflow_versions {action} ROW LEVEL SECURITY;"
    )


def _flush(schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE;")


def backfill_schema_version(apps, schema_editor):
    WorkflowVersion = apps.get_model("workflow", "WorkflowVersion")
    alias = schema_editor.connection.alias
    # Migration 0002 already FORCEd RLS on workflow_versions, and the
    # schema-owner migration role is subject to FORCE RLS without
    # tenant/organization context. Temporarily relax FORCE (restored in
    # finally with deferred constraints flushed) so existing rows are visible
    # during the upgrade backfill.
    _set_force(schema_editor, False)
    try:
        for version in WorkflowVersion.objects.using(alias).all().iterator():
            configuration = version.configuration
            value = (
                configuration.get("schema_version")
                if isinstance(configuration, dict)
                else None
            )
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                WorkflowVersion.objects.using(alias).filter(pk=version.pk).update(
                    schema_version=value
                )
    finally:
        _flush(schema_editor)
        _set_force(schema_editor, True)


TRIGGER_FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION mova_guard_workflow_version_schema_version()
    RETURNS trigger AS $$
    BEGIN
        IF OLD.status IN ('published', 'active', 'retired')
           AND NEW.schema_version IS DISTINCT FROM OLD.schema_version
        THEN
            RAISE EXCEPTION 'published workflow versions are immutable; schema_version cannot change'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfversion_schema_version_immutable';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    (
        "DROP TRIGGER IF EXISTS trg_wfversion_schema_version_immutable "
        "ON workflow_versions"
    ),
    """
    CREATE TRIGGER trg_wfversion_schema_version_immutable
        BEFORE UPDATE ON workflow_versions
        FOR EACH ROW
        EXECUTE FUNCTION mova_guard_workflow_version_schema_version()
    """,
]

TRIGGER_REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS trg_wfversion_schema_version_immutable ON workflow_versions",
    "DROP FUNCTION IF EXISTS mova_guard_workflow_version_schema_version()",
]


def install_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in TRIGGER_FORWARD_SQL:
        schema_editor.execute(statement)


def remove_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in TRIGGER_REVERSE_SQL:
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("workflow", "0003_lifecycle_guards"),
    ]

    operations = [
        migrations.AddField(
            model_name="workflowversion",
            name="schema_version",
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_schema_version, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="workflowversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("schema_version__isnull", True),
                    ("schema_version__gte", 1),
                    _connector="OR",
                ),
                name="ck_wfversion_schema_version_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="workflowversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["draft", "retired"]),
                    ("schema_version__isnull", False),
                    _connector="OR",
                ),
                name="ck_wfversion_validated_requires_schema_version",
            ),
        ),
        migrations.RunPython(install_trigger, remove_trigger),
    ]
