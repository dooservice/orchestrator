"""An authorization link is short: it names the request, and the page's words are made when it is opened."""

from tortoise import fields, migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0006_odoo_authorizations")]

    operations = [
        ops.AddField(
            model_name="OdooAuthorizationModel",
            name="client_name",
            field=fields.CharField(max_length=200, default=""),
        ),
    ]
