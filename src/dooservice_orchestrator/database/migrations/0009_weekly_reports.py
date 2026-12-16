"""The Monday report of each organization, recorded so it goes out once."""

from tortoise import fields, migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0008_usage_load")]

    operations = [
        ops.CreateModel(
            name="WeeklyReportModel",
            fields=[
                ("id", fields.CharField(max_length=64, primary_key=True, unique=True, db_index=True)),
                ("org_id", fields.UUIDField(db_index=True)),
                ("week", fields.DateField()),
                ("delivered", fields.IntField(default=0)),
                ("sent_at", fields.DatetimeField(auto_now=False, auto_now_add=True)),
            ],
            options={"table": "weekly_reports", "app": "models", "pk_attr": "id"},
            bases=["Model"],
        ),
    ]
