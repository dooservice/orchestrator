"""The same guarantees on Postgres, when `DOOSERVICE_TEST_POSTGRES_URL` names a database the
tests may empty. Opt-in (`uv run pytest -m postgres`); the `postgres` CI job runs them."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from dooservice_kernel.constants import MIGRATIONS_TABLE
from dooservice_kernel.migrations import MigrationRunner
import pytest
from tortoise import Tortoise, connections

from dooservice_orchestrator.constants import ORCHESTRATOR
from dooservice_orchestrator.database.constants import DATABASE_CONNECTION, HAND_WRITTEN_INDEXES
from dooservice_orchestrator.database.copying import DatabaseCopy
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.database.locking import DatabaseLock
from dooservice_orchestrator.modules.identity.models import AuthFailureModel
from dooservice_orchestrator.modules.resources.models import ProjectResourcesModel

from ..cli.test_copy_database import LONG_AGO, Seeded

POSTGRES_URL = os.environ.get("DOOSERVICE_TEST_POSTGRES_URL", "")

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not POSTGRES_URL, reason="DOOSERVICE_TEST_POSTGRES_URL is not set"),
]


class EmptyPostgres:
    """Every test starts from an empty public schema. Tortoise refuses to start without a models
    module, and starting creates no table, so any one of ours serves for a bare connection."""

    ANY_MODELS = "dooservice_orchestrator.modules.identity.models"

    @staticmethod
    async def empty() -> None:
        await Tortoise.init(db_url=POSTGRES_URL, modules={"models": [EmptyPostgres.ANY_MODELS]})
        try:
            await connections.get(DATABASE_CONNECTION).execute_script(
                "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
            )
        finally:
            await connections.close_all()

    @staticmethod
    async def applied(url: str) -> list[str]:
        await Tortoise.init(db_url=url, modules={"models": [EmptyPostgres.ANY_MODELS]})
        try:
            rows = await connections.get(DATABASE_CONNECTION).execute_query_dict(f"SELECT name FROM {MIGRATIONS_TABLE}")
        finally:
            await connections.close_all()
        return sorted(row["name"] for row in rows)


class ReplicaLock(DatabaseLock):
    """A lock as another replica holds it: a process lock of its own."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.own = asyncio.Lock()

    def in_process(self, key: str) -> asyncio.Lock:
        return self.own


@pytest.fixture
async def postgres() -> str:
    await EmptyPostgres.empty()
    return POSTGRES_URL


async def test_a_new_postgres_database_is_created_from_the_models_and_stamped(postgres: str, tmp_path: Path) -> None:
    await OrchestratorDatabase.migrations(postgres).ensure_schema()
    await OrchestratorDatabase.migrations(postgres).ensure_schema()

    sqlite = f"sqlite://{tmp_path}/migrated.db"
    await MigrationRunner(OrchestratorDatabase.engine(sqlite), ORCHESTRATOR.baseline).upgrade()
    assert await EmptyPostgres.applied(postgres) == await EmptyPostgres.applied(sqlite)

    await Tortoise.init(db_url=postgres, modules={"models": [EmptyPostgres.ANY_MODELS]})
    try:
        rows = await connections.get(DATABASE_CONNECTION).execute_query_dict("SELECT indexname FROM pg_indexes")
    finally:
        await connections.close_all()
    assert set(HAND_WRITTEN_INDEXES) <= {row["indexname"] for row in rows}


async def test_sqlite_is_copied_into_postgres_with_its_ids_and_timestamps(postgres: str, tmp_path: Path) -> None:
    """The insert is written by hand: in one process that opened SQLite first, the models keep its
    placeholders, which a deployment with one database never meets."""
    seeded = Seeded(tmp_path)
    await seeded.seed()

    report = await DatabaseCopy(seeded.source, postgres).run()

    assert report.intact
    engine = OrchestratorDatabase.engine(postgres)
    await engine.init()
    try:
        assert await AuthFailureModel.all().order_by("id").values_list("id", flat=True) == [1, 3]
        assert (await ProjectResourcesModel.get(project_id=seeded.project_id)).updated_at == LONG_AGO
        added = await connections.get(DATABASE_CONNECTION).execute_query_dict(
            "INSERT INTO auth_failures (action, subject, address, created_at)"
            " VALUES ('signin', 'ana@example.com', '198.51.100.4', now()) RETURNING id"
        )
        assert added[0]["id"] == 4, "the sequence moved past the copied ids"
    finally:
        await engine.close()


async def test_a_database_lock_is_held_across_connections(postgres: str) -> None:
    """Two holders with separate process locks, as two replicas would be, still take turns."""
    await OrchestratorDatabase.migrations(postgres).ensure_schema()
    engine = OrchestratorDatabase.engine(postgres)
    await engine.init()
    order: list[str] = []

    async def hold(lock: DatabaseLock, name: str) -> None:
        async with lock.held("one"):
            order.append(f"{name} in")
            await asyncio.sleep(0.2)
            order.append(f"{name} out")

    try:
        first, second = ReplicaLock("test"), ReplicaLock("test")
        await asyncio.gather(hold(first, "a"), hold(second, "b"))
    finally:
        await engine.close()

    assert order in (["a in", "a out", "b in", "b out"], ["b in", "b out", "a in", "a out"])
