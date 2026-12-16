"""The worker count a proposal to resize production asks for."""

from tortoise import fields, migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0010_pending_workers")]

    operations = [
        ops.AddField(
            model_name="McpProposalModel",
            name="workers",
            field=fields.IntField(null=True),
        ),
    ]
