"""`copy-database` moves every row to an empty database; rehearsed SQLite to SQLite."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import uuid

import pytest
from tortoise import Tortoise, connections
from tortoise.migrations.recorder import MigrationRecorder

from dooservice_orchestrator.database.copying import DatabaseCopy, DatabaseCopyError
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.identity.models import AuthFailureModel
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.resources.models import ProjectResourcesModel

LONG_AGO = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)


class Seeded:
    """A migrated source with a foreign key, a generated id with a gap and a timestamp the
    model would renew on every write."""

    def __init__(self, tmp_path: Path) -> None:
        self.source = f"sqlite://{tmp_path}/source.db"
        self.target = f"sqlite://{tmp_path}/target.db"
        self.project_id = uuid.uuid4()

    async def seed(self) -> None:
        await OrchestratorDatabase.migrations(self.source).upgrade()
        engine = OrchestratorDatabase.engine(self.source)
        await engine.init()
        try:
            agent = await AgentModel.create(agent_id="vps-1", name="vps-1", region="eu", ownership="dedicated")
            await JobModel.create(agent_id=agent.id, kind="env.provision", status="completed")
            for address in ("198.51.100.1", "198.51.100.2", "198.51.100.3"):
                await AuthFailureModel.create(action="signin", subject="ana@example.com", address=address)
            await AuthFailureModel.filter(address="198.51.100.2").delete()
            await ProjectResourcesModel.create(project_id=self.project_id, production_workers=2)
            await ProjectResourcesModel.filter(project_id=self.project_id).update(updated_at=LONG_AGO)
        finally:
            await engine.close()


async def test_every_row_arrives_as_it_was(tmp_path: Path) -> None:
    seeded = Seeded(tmp_path)
    await seeded.seed()

    report = await DatabaseCopy(seeded.source, seeded.target, batch=2).run()

    assert report.intact
    assert report.rows == 1 + 1 + 2 + 1
    engine = OrchestratorDatabase.engine(seeded.target)
    await engine.init()
    try:
        assert await AuthFailureModel.all().order_by("id").values_list("id", flat=True) == [1, 3]
        assert (await ProjectResourcesModel.get(project_id=seeded.project_id)).updated_at == LONG_AGO
        job = await JobModel.get(kind="env.provision")
        assert (await AgentModel.get(id=job.agent_id)).agent_id == "vps-1"
        await AuthFailureModel.create(action="signin", subject="ana@example.com", address="198.51.100.4")
    finally:
        await engine.close()


async def test_a_target_with_rows_is_refused(tmp_path: Path) -> None:
    seeded = Seeded(tmp_path)
    await seeded.seed()
    await DatabaseCopy(seeded.source, seeded.target).run()

    with pytest.raises(DatabaseCopyError, match="already has rows"):
        await DatabaseCopy(seeded.source, seeded.target).run()


async def test_a_source_behind_the_code_is_refused(tmp_path: Path) -> None:
    seeded = Seeded(tmp_path)
    await OrchestratorDatabase.migrations(seeded.source).upgrade()
    await Tortoise.init(config=OrchestratorDatabase.engine(seeded.source).tortoise_config())
    try:
        await MigrationRecorder(connections.get("default")).record_unapplied("models", "0001_initial")
    finally:
        await connections.close_all()

    with pytest.raises(DatabaseCopyError, match="migrate it first"):
        await DatabaseCopy(seeded.source, seeded.target).run()
