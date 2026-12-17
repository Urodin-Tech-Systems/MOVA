"""S2 migration-chain compatibility marker.

The S2 schema is established atomically in 0014. This follow-on is kept
as a valid no-op because an earlier local draft created this filename
before the field-name correction was consolidated into 0014.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("authorization", "0014_s2_conversion_activation")]
    operations = []
