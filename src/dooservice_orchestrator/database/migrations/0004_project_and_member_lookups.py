"""Projects are looked up by organization and memberships by person on every guarded request."""

from tortoise import migrations
from tortoise.indexes import Index
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0003_alerts_resolved_at")]

    operations = [
        ops.AddIndex(model_name="ProjectAgentModel", index=Index(fields=["org_id"])),
        ops.AddIndex(model_name="OrgMemberModel", index=Index(fields=["user_id"])),
    ]
