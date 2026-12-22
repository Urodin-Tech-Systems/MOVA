"""PostgreSQL lifecycle guards for workflow definition persistence (D4.1).

Triggers enforce database-level invariants that application validation alone
cannot guarantee under direct SQL, concurrency or future service defects:

- tenant/organization ownership (and definition ownership on versions) is
  immutable;
- published versions cannot change content or publication evidence after
  publication (only defined lifecycle evidence may advance);
- retired versions are terminal, immutable and cannot be reactivated;
- lifecycle transitions follow draft -> validated -> published -> active ->
  retired (with draft/validated retirement and published direct retirement
  allowed);
- published, active and retired versions cannot be deleted.

The partial unique constraint and unique sequence constraint from migration
0001 enforce one active version per definition and version sequence uniqueness.
Actor foreign keys may be cleared by ``ON DELETE SET NULL`` while their
timestamps remain as durable evidence.
"""
from django.db import migrations

FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION mova_guard_workflow_definition_ownership()
    RETURNS trigger AS $$
    BEGIN
        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
        THEN
            RAISE EXCEPTION 'workflow definition tenant and organization ownership is immutable'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfdef_ownership_immutable';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS trg_wfdef_ownership_immutable ON workflow_definitions",
    """
    CREATE TRIGGER trg_wfdef_ownership_immutable
        BEFORE UPDATE ON workflow_definitions
        FOR EACH ROW
        EXECUTE FUNCTION mova_guard_workflow_definition_ownership()
    """,
    """
    CREATE OR REPLACE FUNCTION mova_guard_workflow_version_lifecycle()
    RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            IF OLD.status IN ('published', 'active', 'retired') THEN
                RAISE EXCEPTION 'published or retired workflow versions cannot be deleted'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_immutable_delete';
            END IF;
            RETURN OLD;
        END IF;

        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
           OR NEW.definition_id IS DISTINCT FROM OLD.definition_id
        THEN
            RAISE EXCEPTION 'workflow version tenant, organization and definition ownership is immutable'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'trg_wfversion_ownership_immutable';
        END IF;

        -- Retired versions are terminal. Actor FKs may only be cleared by
        -- ON DELETE SET NULL; no lifecycle or content field may change.
        IF OLD.status = 'retired' THEN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                RAISE EXCEPTION 'retired workflow versions cannot be reactivated'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_retired_terminal';
            END IF;
            IF (
                to_jsonb(NEW) - 'published_by_id' - 'activated_by_id' - 'retired_by_id'
            ) IS DISTINCT FROM (
                to_jsonb(OLD) - 'published_by_id' - 'activated_by_id' - 'retired_by_id'
            ) THEN
                RAISE EXCEPTION 'retired workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
            IF (NEW.published_by_id IS DISTINCT FROM OLD.published_by_id
                AND NEW.published_by_id IS NOT NULL)
               OR (NEW.activated_by_id IS DISTINCT FROM OLD.activated_by_id
                   AND NEW.activated_by_id IS NOT NULL)
               OR (NEW.retired_by_id IS DISTINCT FROM OLD.retired_by_id
                   AND NEW.retired_by_id IS NOT NULL)
            THEN
                RAISE EXCEPTION 'retired workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
            RETURN NEW;
        END IF;

        -- Published content, creation time and publication evidence are
        -- immutable. Only status and lifecycle evidence may advance.
        IF OLD.status IN ('published', 'active') THEN
            IF NEW.sequence IS DISTINCT FROM OLD.sequence
               OR NEW.configuration IS DISTINCT FROM OLD.configuration
               OR NEW.created_at IS DISTINCT FROM OLD.created_at
               OR NEW.published_at IS DISTINCT FROM OLD.published_at
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;

            -- Actor FKs may only be cleared by ON DELETE SET NULL.
            IF NEW.published_by_id IS DISTINCT FROM OLD.published_by_id
               AND NEW.published_by_id IS NOT NULL
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;

            -- Activation evidence may only be set on published -> active.
            IF OLD.activated_at IS NOT NULL
               AND NEW.activated_at IS DISTINCT FROM OLD.activated_at
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
            IF NEW.activated_at IS DISTINCT FROM OLD.activated_at
               AND NOT (
                   OLD.status = 'published'
                   AND NEW.status = 'active'
                   AND OLD.activated_at IS NULL
               )
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
            IF NEW.activated_by_id IS DISTINCT FROM OLD.activated_by_id
               AND NEW.activated_by_id IS NOT NULL
               AND NOT (
                   OLD.status = 'published'
                   AND NEW.status = 'active'
                   AND OLD.activated_by_id IS NULL
               )
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;

            -- Retirement evidence may only be set on transition to retired.
            IF NEW.retired_at IS DISTINCT FROM OLD.retired_at
               AND NOT (NEW.status = 'retired' AND OLD.retired_at IS NULL)
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
            IF NEW.retired_by_id IS DISTINCT FROM OLD.retired_by_id
               AND NEW.retired_by_id IS NOT NULL
               AND NOT (NEW.status = 'retired' AND OLD.retired_by_id IS NULL)
            THEN
                RAISE EXCEPTION 'published workflow versions are immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_published_immutable';
            END IF;
        END IF;

        IF NEW.status IS DISTINCT FROM OLD.status THEN
            IF NOT (
                (OLD.status = 'draft' AND NEW.status IN ('validated', 'retired'))
                OR (
                    OLD.status = 'validated'
                    AND NEW.status IN ('draft', 'published', 'retired')
                )
                OR (
                    OLD.status = 'published'
                    AND NEW.status IN ('active', 'retired')
                )
                OR (OLD.status = 'active' AND NEW.status = 'retired')
            ) THEN
                -- psycopg requires literal percent signs to be doubled in
                -- SQL passed through schema_editor.execute.
                RAISE EXCEPTION 'invalid workflow version lifecycle transition from %% to %%',
                    OLD.status, NEW.status
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'trg_wfversion_lifecycle_transition';
            END IF;
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS trg_wfversion_lifecycle_guard ON workflow_versions",
    """
    CREATE TRIGGER trg_wfversion_lifecycle_guard
        BEFORE UPDATE OR DELETE ON workflow_versions
        FOR EACH ROW
        EXECUTE FUNCTION mova_guard_workflow_version_lifecycle()
    """,
]

REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS trg_wfversion_lifecycle_guard ON workflow_versions",
    "DROP FUNCTION IF EXISTS mova_guard_workflow_version_lifecycle()",
    "DROP TRIGGER IF EXISTS trg_wfdef_ownership_immutable ON workflow_definitions",
    "DROP FUNCTION IF EXISTS mova_guard_workflow_definition_ownership()",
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
    dependencies = [
        ("workflow", "0002_rls_policies"),
    ]

    operations = [
        migrations.RunPython(install_guards, remove_guards),
    ]
