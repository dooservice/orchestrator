"""The legacy 255-character capabilities column goes: the full list has its own column.

SQLite drops a column by rebuilding the table, which loses the index written by hand.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0004_project_and_member_lookups")]

    operations = [
        ops.RemoveField(model_name="AgentModel", name="capabilities"),
        ops.RunSQL(
            "CREATE UNIQUE INDEX IF NOT EXISTS uid_agents_local_domain ON agents (local_domain) WHERE local_domain <> ''",
            reverse_sql="DROP INDEX IF EXISTS uid_agents_local_domain",
        ),
    ]
