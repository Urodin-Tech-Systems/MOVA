# Generated for D3.6b S2 actor-deletion evidence semantics.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("authorization", "0015_s2_correct_field_names"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="delegationgrant",
            name="ck_dgrant_governance_pair",
        ),
        migrations.RemoveConstraint(
            model_name="delegationgrant",
            name="ck_dgrant_suspended_pair",
        ),
        migrations.RemoveConstraint(
            model_name="delegationgrant",
            name="ck_dgrant_revoked_pair",
        ),
        migrations.AddConstraint(
            model_name="delegationgrant",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("governance_approved_by__isnull", True))
                    | models.Q(("governance_approved_at__isnull", False))
                ),
                name="ck_dgrant_governance_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="delegationgrant",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("suspended_by__isnull", True))
                    | models.Q(("suspended_at__isnull", False))
                ),
                name="ck_dgrant_suspended_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="delegationgrant",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("revoked_by__isnull", True))
                    | models.Q(("revoked_at__isnull", False))
                ),
                name="ck_dgrant_revoked_pair",
            ),
        ),
    ]
