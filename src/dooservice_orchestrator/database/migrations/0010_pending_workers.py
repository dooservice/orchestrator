"""A worker change left for the server's maintenance window."""

from tortoise import fields, migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0009_weekly_reports")]

    operations = [
        ops.AddField(
            model_name="ProjectResourcesModel",
            name="pending_workers",
            field=fields.IntField(null=True),
        ),
    ]
