"""Every row of one orchestrator database into another, empty one: SQLite to Postgres when the
time comes, or SQLite to SQLite to rehearse it."""

from __future__ import annotations

from collections.abc import Iterable

import msgspec
from spica.database.connection import SqlitePragmas
from spica.database.constants import MIGRATIONS_TABLE
from tortoise import Tortoise, connections
from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.fields.relational import ForeignKeyFieldInstance
from tortoise.models import Model
from tortoise.transactions import in_transaction

from .constants import (
    ANY_ROW_SQL,
    APPLIED_MIGRATIONS_SQL,
    COPY_BATCH_ROWS,
    COPY_TARGET_CONNECTION,
    COUNT_ROWS_SQL,
    DATABASE_CONNECTION,
    POSTGRES_DIALECT,
    RESET_SEQUENCE_SQL,
)
from .engine import OrchestratorDatabase


class DatabaseCopyError(RuntimeError):
    """The copy did not start: nothing was written to the target."""


class TableCount(msgspec.Struct, frozen=True):
    table: str
    source: int
    target: int

    @property
    def matches(self) -> bool:
        return self.source == self.target


class CopyReport(msgspec.Struct, frozen=True):
    tables: list[TableCount]

    @property
    def intact(self) -> bool:
        return all(count.matches for count in self.tables)

    @property
    def rows(self) -> int:
        return sum(count.target for count in self.tables)


class DependencyOrder:
    """Tables ordered so each comes after those its foreign keys point at."""

    @staticmethod
    def parents(model: type[Model]) -> set[type[Model]]:
        fields = model._meta.fields_map.values()
        return {field.related_model for field in fields if isinstance(field, ForeignKeyFieldInstance)} - {model}

    @classmethod
    def of(cls, models: Iterable[type[Model]]) -> list[type[Model]]:
        remaining = sorted(models, key=cls.table_of)
        ordered: list[type[Model]] = []
        while remaining:
            ready = [model for model in remaining if cls.parents(model) <= set(ordered)]
            if not ready:
                raise DatabaseCopyError(
                    f"foreign keys go round in a circle among {[cls.table_of(m) for m in remaining]}"
                )
            ordered.extend(ready)
            remaining = [model for model in remaining if model not in ready]
        return ordered

    @staticmethod
    def table_of(model: type[Model]) -> str:
        return model._meta.db_table


class DatabaseCopy:
    """The target is brought to the code's schema first, the way `migrate` would (a new
    Postgres database is created from the models), and must hold no rows. The source must
    have every migration the code has: run `migrate` on it first. Rows are read through the
    models and written in one transaction, so a copy that fails leaves the target empty;
    timestamps and ids are kept as they are, and Postgres sequences move past the copied ids.
    """

    def __init__(self, source_url: str, target_url: str, batch: int = COPY_BATCH_ROWS) -> None:
        self.source_url = source_url
        self.target_url = target_url
        self.batch = batch

    def config(self) -> dict:
        config = OrchestratorDatabase.engine(self.source_url).tortoise_config()
        config["connections"][COPY_TARGET_CONNECTION] = SqlitePragmas.applied(self.target_url)
        return config

    async def run(self) -> CopyReport:
        await OrchestratorDatabase.migrations(self.target_url).ensure_schema()
        await Tortoise.init(config=self.config())
        try:
            source = connections.get(DATABASE_CONNECTION)
            target = connections.get(COPY_TARGET_CONNECTION)
            await self.ensure_same_migrations(source, target)
            models = DependencyOrder.of([model for app in Tortoise.apps.values() for model in app.values()])
            await self.ensure_empty(models, target)
            async with in_transaction(COPY_TARGET_CONNECTION) as writing:
                for model in models:
                    await self.copy(model, source, writing)
                if writing.capabilities.dialect == POSTGRES_DIALECT:
                    await self.move_sequences(models, writing)
            return CopyReport([await self.count(model, source, target) for model in models])
        finally:
            await connections.close_all()

    @staticmethod
    async def applied(connection: BaseDBAsyncClient) -> list[tuple[str, str]]:
        rows = await connection.execute_query_dict(APPLIED_MIGRATIONS_SQL.format(table=MIGRATIONS_TABLE))
        return [(row["app"], row["name"]) for row in rows]

    async def ensure_same_migrations(self, source: BaseDBAsyncClient, target: BaseDBAsyncClient) -> None:
        missing = sorted(set(await self.applied(target)) - set(await self.applied(source)))
        if missing:
            raise DatabaseCopyError(
                f"the source lacks {len(missing)} migrations, up to {missing[-1][1]}: migrate it first"
            )

    @staticmethod
    async def ensure_empty(models: list[type[Model]], target: BaseDBAsyncClient) -> None:
        for model in models:
            _, rows = await target.execute_query(ANY_ROW_SQL.format(table=model._meta.db_table))
            if rows:
                raise DatabaseCopyError(
                    f"the target already has rows in {model._meta.db_table}: copy into an empty one"
                )

    async def copy(self, model: type[Model], source: BaseDBAsyncClient, writing: BaseDBAsyncClient) -> None:
        """Written with every column, the generated id included; a value is converted as the
        model converts it, with the model class in place of a row so no timestamp is renewed."""
        executor = writing.executor_class(model=model, db=writing)
        fields = model._meta.fields_map
        columns = executor.regular_columns_all
        done = 0
        while True:
            rows = await model.all().using_db(source).order_by(model._meta.pk_attr).offset(done).limit(self.batch)
            if not rows:
                return
            values = [[fields[name].to_db_value(getattr(row, name), model) for name in columns] for row in rows]
            await writing.execute_many(executor.insert_query_all, values)
            done += len(rows)

    @staticmethod
    async def move_sequences(models: list[type[Model]], writing: BaseDBAsyncClient) -> None:
        for model in models:
            for column in model._meta.generated_db_fields:
                await writing.execute_query(RESET_SEQUENCE_SQL.format(table=model._meta.db_table, column=column))

    @staticmethod
    async def count(model: type[Model], source: BaseDBAsyncClient, target: BaseDBAsyncClient) -> TableCount:
        table = model._meta.db_table
        counted = await target.execute_query_dict(COUNT_ROWS_SQL.format(table=table))
        return TableCount(table, await model.all().using_db(source).count(), int(counted[0]["rows"]))
