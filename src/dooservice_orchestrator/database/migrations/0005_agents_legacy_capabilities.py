"""The legacy 255-character capabilities column goes: the full list has its own column."""

from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.migrations.schema_editor.base import BaseSchemaEditor
from tortoise.migrations.schema_generator.state import State


class DropColumn(ops.RemoveField):
    """SQLite removes a field by rebuilding its table, which fails while other tables point at
    it; dropping the column in place does not rebuild anything."""

    async def database_forward(
        self,
        app_label: str,
        old_state: State,
        new_state: State,
        state_editor: BaseSchemaEditor | None = None,
    ) -> None:
        if not state_editor:
            return
        model = old_state.apps.get_model(f"{app_label}.{self.model_name}")
        await state_editor.client.execute_script(f"ALTER TABLE {model._meta.db_table} DROP COLUMN {self.name}")


class Migration(migrations.Migration):
    dependencies = [("models", "0004_project_and_member_lookups")]

    operations = [DropColumn(model_name="AgentModel", name="capabilities")]
