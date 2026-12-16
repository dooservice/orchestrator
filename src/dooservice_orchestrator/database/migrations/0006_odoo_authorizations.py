"""Each person reads an environment's Odoo as the Odoo user they authorized there."""

from uuid import uuid4

from tortoise import fields, migrations
from tortoise.indexes import Index
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0005_agents_legacy_capabilities")]

    operations = [
        ops.CreateModel(
            name="OdooAuthorizationModel",
            fields=[
                ("id", fields.UUIDField(primary_key=True, default=uuid4, unique=True, db_index=True)),
                ("request", fields.CharField(max_length=64, unique=True)),
                ("user_id", fields.UUIDField()),
                ("project_id", fields.UUIDField()),
                ("environment_id", fields.CharField(max_length=64, db_index=True)),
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
