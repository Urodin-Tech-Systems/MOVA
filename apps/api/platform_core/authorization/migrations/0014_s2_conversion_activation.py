"""D3.6b S2: atomic conversion completion/closure evidence (ADR-030)."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def install_completed_conversion_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION mova_guard_completed_conversion_immutable()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'completed'
               AND (
                 to_jsonb(NEW) - 'completed_by_id' - 'closed_by_id' - 'linked_by_id'
               ) IS DISTINCT FROM (
                 to_jsonb(OLD) - 'completed_by_id' - 'closed_by_id' - 'linked_by_id'
               )
            THEN
                RAISE EXCEPTION 'completed delegation conversions are immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    schema_editor.execute(
        "DROP TRIGGER IF EXISTS trg_dconv_completed_immutable ON delegation_conversions"
    )
    schema_editor.execute(
        """
        CREATE TRIGGER trg_dconv_completed_immutable
        BEFORE UPDATE ON delegation_conversions
        FOR EACH ROW EXECUTE FUNCTION mova_guard_completed_conversion_immutable()
        """
    )


def remove_completed_conversion_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        "DROP TRIGGER IF EXISTS trg_dconv_completed_immutable ON delegation_conversions"
    )
    schema_editor.execute(
        "DROP FUNCTION IF EXISTS mova_guard_completed_conversion_immutable()"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0013_delegationconversion_rls"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="delegationconversion", name="completed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="delegation_conversions_completed",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="completion_kind",
            field=models.CharField(blank=True, db_default="", max_length=32),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="closed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="delegation_conversions_closed",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="closed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="last_activation_blocker",
            field=models.CharField(blank=True, db_default="", max_length=64),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="last_blocked_fingerprint",
            field=models.CharField(blank=True, db_default="", max_length=64),
        ),
        migrations.AddField(
            model_name="delegationconversion", name="last_blocked_grant_version",
            field=models.PositiveIntegerField(db_default=0, default=0),
        ),
        migrations.AddField(
            model_name="delegation", name="revoked_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="delegations_revoked", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="delegation", name="revoked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="delegation", name="revocation_reason",
            field=models.TextField(blank=True, db_default=""),
        ),
        migrations.AddField(
            model_name="delegationgrant", name="withdrawn_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="delegation_grants_withdrawn", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="delegationgrant", name="withdrawn_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="delegationconversion", name="status",
            field=models.CharField(
                choices=[
                    ("prepared", "Prepared"), ("linked", "Linked to grant"),
                    ("completed", "Completed"), ("closed", "Closed"),
                    ("aborted", "Aborted (superseded)"),
                ],
                default="prepared", max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="delegationgrant", name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending acceptance"), ("active", "Active"),
                    ("suspended", "Suspended"), ("revoked", "Revoked"),
                    ("expired", "Expired"), ("withdrawn", "Withdrawn"),
                ],
                default="pending", max_length=32,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="delegationconversion", name="ck_dconv_status_grant_pair",
        ),
        migrations.AddConstraint(
            model_name="delegationconversion",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(status="prepared", resulting_grant__isnull=True)
                    | models.Q(
                        status__in=["linked", "completed", "closed"],
                        resulting_grant__isnull=False,
                    )
                    | models.Q(status="aborted", resulting_grant__isnull=True)
                ),
                name="ck_dconv_status_grant_pair",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="delegationconversion", name="ck_dconv_linked_pair",
        ),
        migrations.AddConstraint(
            model_name="delegationconversion",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(status__in=["prepared", "aborted"], linked_at__isnull=True)
                    | models.Q(
                        status__in=["linked", "completed", "closed"],
                        linked_at__isnull=False,
                    )
                ),
                name="ck_dconv_linked_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="delegationconversion",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(
                        status="completed", completed_at__isnull=False,
                        completion_kind__in=["activation", "link_existing_active"],
                        closed_at__isnull=True,
                    )
                    | models.Q(
                        status="closed", closed_at__isnull=False,
                        completed_at__isnull=True, completion_kind="",
                    )
                    | models.Q(
                        status__in=["prepared", "linked", "aborted"],
                        completed_at__isnull=True, closed_at__isnull=True,
                        completion_kind="",
                    )
                ),
                name="ck_dconv_terminal_evidence",
            ),
        ),
        migrations.AddConstraint(
            model_name="delegationgrant",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(status="withdrawn", withdrawn_at__isnull=False)
                    | (
                        ~models.Q(status="withdrawn")
                        & models.Q(withdrawn_at__isnull=True)
                    )
                ),
                name="ck_dgrant_withdrawn_timestamp",
            ),
        ),
        migrations.RunPython(
            install_completed_conversion_guard,
            remove_completed_conversion_guard,
        ),
    ]
