"""An opened alert learns when it was resolved, so what is open is read without the history.

Each opened row takes the time of the next event of its subject and kind; one with none is open.
"""

from tortoise import fields, migrations
from tortoise.indexes import Index
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0002_backup_copies_released")]

    operations = [
        ops.AddField(
            model_name="AlertModel",
            name="resolved_at",
            field=fields.DatetimeField(null=True, auto_now=False, auto_now_add=False),
        ),
        ops.AddIndex(model_name="AlertModel", index=Index(fields=["state", "resolved_at"])),
        ops.RunSQL(
            "UPDATE alerts SET resolved_at = ("
            "SELECT MIN(newer.occurred_at) FROM alerts AS newer"
            " WHERE newer.subject_id = alerts.subject_id AND newer.kind = alerts.kind"
            " AND newer.occurred_at > alerts.occurred_at"
            ") WHERE state = 'opened'"
        ),
    ]
