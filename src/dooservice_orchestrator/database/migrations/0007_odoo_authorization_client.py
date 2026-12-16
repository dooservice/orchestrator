"""An authorization link is short: it names the request, and the page's words are made when it is opened.

The table is made again with the AI that asked: it held only requests that wait 10 minutes.
"""

from uuid import uuid4

from tortoise import fields, migrations
from tortoise.indexes import Index
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0006_odoo_authorizations")]

    operations = [
        ops.DeleteModel(name="OdooAuthorizationModel"),
        ops.CreateModel(
            name="OdooAuthorizationModel",
            fields=[
                ("id", fields.UUIDField(primary_key=True, default=uuid4, unique=True, db_index=True)),
                ("request", fields.CharField(max_length=64, unique=True)),
                ("user_id", fields.UUIDField()),
                ("project_id", fields.UUIDField()),
                ("environment_id", fields.CharField(max_length=64, db_index=True)),
                ("client_name", fields.CharField(max_length=200, default="")),
                ("odoo_uid", fields.IntField(null=True)),
                ("odoo_login", fields.CharField(max_length=255, default="")),
                ("odoo_name", fields.CharField(max_length=255, default="")),
                ("created_at", fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ("expires_at", fields.DatetimeField(db_index=True, auto_now=False, auto_now_add=False)),
            ],
            options={
                "table": "odoo_authorizations",
                "app": "models",
                "pk_attr": "id",
                "indexes": [Index(fields=["user_id", "environment_id"])],
            },
            bases=["Model"],
        ),
    ]
