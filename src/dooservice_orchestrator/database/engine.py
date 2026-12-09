from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.catalog import TableCatalog
from dooservice_kernel.constants import MIGRATIONS_TABLE
from dooservice_kernel.db import DatabaseEngine
from dooservice_kernel.migrations import MigrationRunner
from dooservice_kernel.registry import Module, ModuleRegistry
from dooservice_kernel.schemas import SchemaApp
from tortoise import Tortoise, connections

from dooservice_orchestrator.constants import ORCHESTRATOR
from dooservice_orchestrator.modules.registry import OrchestratorModules

from .constants import DATABASE_CONNECTION, HAND_WRITTEN_INDEXES, SQLITE_DIALECT


class HandWrittenIndexes:
    """The indexes the models cannot declare: the application's own and those a module names
    in `hand_written_indexes`, each by name with its table and statement."""

    @staticmethod
    def of(modules: Sequence[Module]) -> dict[str, tuple[str, str]]:
        found = dict(HAND_WRITTEN_INDEXES)
        for module in modules:
            found.update(getattr(module, "hand_written_indexes", {}))
        return found


class OrchestratorEngine(DatabaseEngine):
    """A schema built from the models carries the hand-written indexes too, so a test database
    refuses what production refuses. An index on a table of a module left out is skipped."""

    def __init__(
        self,
        url: str,
        model_modules: Sequence[str],
        migrations: str = "",
        apps: Sequence[SchemaApp] = (),
        indexes: Mapping[str, tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(url, model_modules, migrations, apps)
        self.indexes = dict(HAND_WRITTEN_INDEXES if indexes is None else indexes)

    async def create_schemas(self) -> None:
        await super().create_schemas()
        connection = connections.get(DATABASE_CONNECTION)
        tables = TableCatalog(connection)
        for table, statement in self.indexes.values():
            if await tables.has(table):
                await connection.execute_script(statement)


class OrchestratorMigrations(MigrationRunner):
    """SQLite is migrated step by step from the first migration of each chain.

    Any other database starts from the models instead: it is created from them with the
    hand-written indexes and stamped at the latest migration of every chain. Each migration
    after the first is written to run on both.
    """

    engine: OrchestratorEngine

    async def needs_creating(self) -> bool:
        await Tortoise.init(config=self.engine.tortoise_config())
        try:
            dialect = connections.get(DATABASE_CONNECTION).capabilities.dialect
            return dialect != SQLITE_DIALECT and not await self.table_exists(MIGRATIONS_TABLE)
        finally:
            await connections.close_all()

    async def create(self) -> None:
        await self.engine.init()
        try:
            await self.engine.create_schemas()
        finally:
            await self.engine.close()
        await self.run_migrate(fake=True)

    async def upgrade(self) -> None:
        if await self.needs_creating():
            await self.create()
        await super().upgrade()


class OrchestratorDatabase:
    @staticmethod
    def engine(url: str) -> OrchestratorEngine:
        registry = ModuleRegistry(OrchestratorModules.enabled_modules())
        return OrchestratorEngine(
            url,
            registry.orm_model_modules(),
            ORCHESTRATOR.migrations,
            registry.schema_apps(),
            HandWrittenIndexes.of(registry.modules),
        )

    @staticmethod
    def migrations(url: str) -> OrchestratorMigrations:
        return OrchestratorMigrations(OrchestratorDatabase.engine(url), ORCHESTRATOR.baseline, ORCHESTRATOR.squash)

    @staticmethod
    def on_sqlite(url: str) -> bool:
        return url.startswith(SQLITE_DIALECT)
