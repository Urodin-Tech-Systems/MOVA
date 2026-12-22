"""Close workflow creation-time ownership and lifecycle bypasses (D4 review)."""

from django.db import migrations

FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION mova_guard_workflow_definition_tenant_consistency()
    RETURNS trigger AS $$
    DECLARE organization_tenant uuid;
    BEGIN
        SELECT tenant_id INTO organization_tenant
          FROM organizations WHERE id = NEW.organization_id;
        IF organization_tenant IS NULL OR organization_tenant IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'workflow definition organization must belong to its tenant'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfdef_tenant_consistency';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_wfdef_tenant_consistency
        BEFORE INSERT ON workflow_definitions
        FOR EACH ROW
        EXECUTE FUNCTION mova_guard_workflow_definition_tenant_consistency()
    """,
    """
    CREATE OR REPLACE FUNCTION mova_guard_workflow_version_insert()
    RETURNS trigger AS $$
    DECLARE definition_tenant uuid;
    DECLARE definition_organization uuid;
    DECLARE organization_tenant uuid;
    BEGIN
        SELECT tenant_id, organization_id
          INTO definition_tenant, definition_organization
          FROM workflow_definitions WHERE id = NEW.definition_id;
        SELECT tenant_id INTO organization_tenant
          FROM organizations WHERE id = NEW.organization_id;

        IF definition_tenant IS NULL
           OR definition_tenant IS DISTINCT FROM NEW.tenant_id
           OR definition_organization IS DISTINCT FROM NEW.organization_id
           OR organization_tenant IS DISTINCT FROM NEW.tenant_id
        THEN
            RAISE EXCEPTION 'workflow version ownership must match its definition and organization'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfversion_tenant_consistency';
        END IF;

        IF NEW.status IS DISTINCT FROM 'draft'
           OR NEW.published_at IS NOT NULL
           OR NEW.published_by_id IS NOT NULL
           OR NEW.activated_at IS NOT NULL
           OR NEW.activated_by_id IS NOT NULL
           OR NEW.retired_at IS NOT NULL
           OR NEW.retired_by_id IS NOT NULL
        THEN
            RAISE EXCEPTION 'workflow versions must be created as drafts without lifecycle evidence'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfversion_insert_draft_only';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_wfversion_insert_guard
        BEFORE INSERT ON workflow_versions
        FOR EACH ROW
        EXECUTE FUNCTION mova_guard_workflow_version_insert()
    """,
]

REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS trg_wfversion_insert_guard ON workflow_versions",
    "DROP FUNCTION IF EXISTS mova_guard_workflow_version_insert()",
    "DROP TRIGGER IF EXISTS trg_wfdef_tenant_consistency ON workflow_definitions",
    "DROP FUNCTION IF EXISTS mova_guard_workflow_definition_tenant_consistency()",
]


def install_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in FORWARD_SQL:
        schema_editor.execute(statement)


def remove_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in REVERSE_SQL:
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("workflow", "0004_workflow_schema_version")]
    operations = [migrations.RunPython(install_guards, remove_guards)]
