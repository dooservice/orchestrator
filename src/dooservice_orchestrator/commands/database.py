"""The database: migrating it and copying it to another engine."""

from __future__ import annotations

import logging
from typing import Annotated

from cyclopts import Parameter

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.database.copying import DatabaseCopy, DatabaseCopyError
from dooservice_orchestrator.database.engine import OrchestratorDatabase, OrchestratorMigrations

log = logging.getLogger(__name__)


class DatabaseCommands:
    def migration_runner(self) -> OrchestratorMigrations:
        return OrchestratorDatabase.migrations(OrchestratorSettings.load().database.url)

    async def migrate(self) -> None:
        """Apply pending database migrations and exit.

        An empty database other than SQLite is created from the models and stamped at the
        latest migration instead; one from before a squash is moved to the new chains first,
        as at startup.
        """
        await self.migration_runner().ensure_schema()

    async def baseline(self) -> None:
        """Stamp the initial migration on a pre-migration database and exit."""
        await self.migration_runner().stamp_baseline()

    async def copy_database(
        self,
        *,
        source: Annotated[str, Parameter(name="--from")],
        target: Annotated[str, Parameter(name="--to")],
    ) -> None:
        """Copy every row of one database into another, empty one, and compare the counts.

        For moving from SQLite to Postgres: stop the orchestrator, back the SQLite file up,
        copy, point `[database] url` at the new one. The target is given the current schema
        first; the source must have every migration (run `migrate` on it first). One
        transaction: a copy that fails leaves the target empty. Exits 1 when a count differs.

        Args:
            source: URL of the database copied from, e.g. sqlite:///data/orchestrator.db.
            target: URL of the empty database copied into, e.g. postgres://user:pass@host:5432/orchestrator.
        """
        try:
            report = await DatabaseCopy(source, target).run()
        except DatabaseCopyError as refused:
            raise SystemExit(f"Nothing was copied: {refused}") from refused
        for count in report.tables:
            mark = "ok" if count.matches else "DIFFERS"
            print(f"  {count.table:<40} {count.source:>9} → {count.target:<9} {mark}")
        print(f"\n{report.rows} rows in {len(report.tables)} tables.")
        if not report.intact:
            print("Some counts differ: do not switch to the target.")
        raise SystemExit(0 if report.intact else 1)
