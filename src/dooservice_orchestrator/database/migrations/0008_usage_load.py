"""Each environment's load is kept hour by hour for a month, and day by day with its storage."""

from tortoise import fields, migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0007_odoo_authorization_client")]

    operations = [
        ops.CreateModel(
            name="UsageHourlyModel",
            fields=[
                ("id", fields.CharField(max_length=64, primary_key=True, unique=True, db_index=True)),
                ("hour", fields.DatetimeField(db_index=True, auto_now=False, auto_now_add=False)),
                ("environment_id", fields.UUIDField(db_index=True)),
                ("project_id", fields.UUIDField(db_index=True)),
                ("org_id", fields.UUIDField(db_index=True)),
                ("samples", fields.IntField(default=0)),
                ("requests", fields.IntField(default=0)),
                ("server_errors", fields.IntField(default=0)),
                ("p95_ms", fields.IntField(default=0)),
                ("memory_sum_bytes", fields.BigIntField(default=0)),
                ("memory_peak_bytes", fields.BigIntField(default=0)),
                ("memory_limit_bytes", fields.BigIntField(default=0)),
                ("cpu_sum", fields.FloatField(default=0)),
                ("cpu_peak", fields.FloatField(default=0)),
                ("restarts", fields.IntField(default=0)),
                ("out_of_memory", fields.IntField(default=0)),
                ("db_bytes", fields.BigIntField(default=0)),
                ("filestore_bytes", fields.BigIntField(default=0)),
            ],
            options={"table": "usage_hourly", "app": "models", "pk_attr": "id"},
            bases=["Model"],
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="requests",
            field=fields.IntField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="server_errors",
            field=fields.IntField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="p95_ms",
            field=fields.IntField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="memory_peak_bytes",
            field=fields.BigIntField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="cpu_mean",
            field=fields.FloatField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="restarts",
            field=fields.IntField(default=0, db_default=0),
        ),
        ops.AddField(
            model_name="UsageDailyModel",
            name="out_of_memory",
            field=fields.IntField(default=0, db_default=0),
        ),
    ]
