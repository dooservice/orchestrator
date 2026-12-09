"""A temporary copy of production: on its branch, neutralized, listed with when it goes, and
deleted once its day is up — but never anything that is not a development environment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from dooservice_orchestrator.modules.environments.temporary import TemporaryEnvironmentModel
from dooservice_orchestrator.modules.environments.temporary_sweeper import TemporaryCopiesSweeper
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from .test_clone_branches import linked
from .test_clone_from_backup import clone
from .test_environments import ENV

BACKUP_ID = "0c5e0f6a-3c1b-4f53-9d7e-1b2a3c4d5e6f"


async def test_a_temporary_copy_takes_production_as_it_is(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await linked(factory, fake_transport)

    response = await clone(client, str(project.project_id), temporary=True, neutralize=False, backup_id=BACKUP_ID)

    sent = fake_transport.dispatches[-1][2]
    assert (sent["branch"], sent["neutralize"], sent["backup_id"]) == ("release", True, "")
    kept = await TemporaryEnvironmentModel.get(environment_id=response.json()["environment_id"])
    assert kept.expires_at > datetime.now(UTC) + timedelta(hours=23)


async def test_the_list_says_when_a_copy_goes(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await linked(factory, fake_transport)
    copy = (await clone(client, str(project.project_id), temporary=True)).json()["environment_id"]
    fake_transport.replies["query.environments"] = {
        "environments": [{"id": ENV, "mode": "production"}, {"id": copy, "mode": "development"}]
    }

    listed = (await client.get(f"/api/v2/projects/{project.project_id}/environments")).json()["environments"]

    assert listed[0]["temporary_until"] is None
    assert listed[1]["temporary_until"] is not None


async def test_an_expired_copy_is_deleted(app, factory: Factory, fake_transport: FakeTransport) -> None:
    project = await linked(factory, fake_transport)
    past = datetime.now(UTC) - timedelta(minutes=1)
    await TemporaryEnvironmentModel.create(
        environment_id="0c0b1e5e-0000-4000-8000-00000000c0b1",
        project_id=project.project_id,
        created_by=project.user_id,
        expires_at=past,
    )
    await TemporaryEnvironmentModel.create(
        environment_id=ENV, project_id=project.project_id, created_by=project.user_id, expires_at=past
    )
    fake_transport.replies["query.environments"] = {
        "environments": [
            {"id": ENV, "mode": "production"},
            {"id": "0c0b1e5e-0000-4000-8000-00000000c0b1", "mode": "development"},
        ]
    }
    fake_transport.replies["env.delete"] = {"ok": True}
    sweeper = TemporaryCopiesSweeper(app)

    for copy in await sweeper.copies.expired():
        await sweeper.end(copy)

    deleted = [args["environment_id"] for _, kind, args in fake_transport.requests if kind == "env.delete"]
    assert deleted == ["0c0b1e5e-0000-4000-8000-00000000c0b1"]
    assert await TemporaryEnvironmentModel.all().count() == 0
