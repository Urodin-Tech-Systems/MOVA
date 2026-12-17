# D3.6b S2: persist legacy revocation evidence on conversion records.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def update_completed_conversion_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION mova_guard_completed_conversion_immutable()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'completed'
               AND (
                 to_jsonb(NEW) - 'completed_by_id' - 'closed_by_id'
                 - 'linked_by_id' - 'legacy_revoked_by_id'
               ) IS DISTINCT FROM (
                 to_jsonb(OLD) - 'completed_by_id' - 'closed_by_id'
                 - 'linked_by_id' - 'legacy_revoked_by_id'
               )
            THEN
                RAISE EXCEPTION 'completed delegation conversions are immutable'
                    USING ERRCODE = '23514', CONSTRAINT = 'trg_guard_completed_conversion_immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )


def restore_completed_conversion_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION mova_guard_completed_conversion_immutable()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'completed'
               AND (
                 to_jsonb(NEW) - 'completed_by_id' - 'closed_by_id'
                 - 'linked_by_id'
               ) IS DISTINCT FROM (
                 to_jsonb(OLD) - 'completed_by_id' - 'closed_by_id'
                 - 'linked_by_id'
               )
            THEN
                RAISE EXCEPTION 'completed delegation conversions are immutable'
                    USING ERRCODE = '23514', CONSTRAINT = 'trg_guard_completed_conversion_immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0016_actor_fk_set_null_evidence"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="delegationconversion",
            name="legacy_revoked_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="delegation_conversions_legacy_revoked",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="delegationconversion",
            name="legacy_revoked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="delegationconversion",
            constraint=models.CheckConstraint(
                condition=(
                    (
                        models.Q(("legacy_revoked_at__isnull", False), ("status", "completed"))
                        | models.Q(("status", "closed"))
                        | models.Q(
                            ("legacy_revoked_at__isnull", True),
                            ("status__in", ["prepared", "linked", "aborted"]),
                        )
                    )
                    & (
                        models.Q(("legacy_revoked_by__isnull", True))
                        | models.Q(("legacy_revoked_at__isnull", False))
                    )
                ),
                name="ck_dconv_legacy_revocation_evidence",
            ),
        ),
        migrations.RunPython(
            update_completed_conversion_guard,
            restore_completed_conversion_guard,
        ),
    ]
