"""A temporary copy that expired on a server with status pages: its address says so for a
week, so its name stays in the zone until then, and the copy is no longer listed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.environments.temporary import TemporaryCopies, TemporaryEnvironmentModel
from dooservice_orchestrator.modules.environments.temporary_sweeper import TemporaryCopiesSweeper
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability

from .test_clone_branches import linked
from .test_environments import ENV


async def expired_copy(factory: Factory, fake_transport: FakeTransport, capabilities: str):
    project = await linked(factory, fake_transport)
    await AgentModel.filter(id=project.agent_id).update(announced_capabilities=capabilities)
    await TemporaryEnvironmentModel.create(
        environment_id="0c0b1e5e-0000-4000-8000-00000000c0b1",
        project_id=project.project_id,
        created_by=project.user_id,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    fake_transport.replies["query.environments"] = {
        "environments": [
            {"id": ENV, "mode": "production"},
            {"id": "0c0b1e5e-0000-4000-8000-00000000c0b1", "mode": "development"},
        ]
    }
    fake_transport.replies["env.delete"] = {"ok": True}
    return project


async def test_the_copy_goes_and_its_address_stays_a_week(app, factory: Factory, fake_transport: FakeTransport) -> None:
    project = await expired_copy(factory, fake_transport, str(AgentCapability.STATUS_PAGES))

    await TemporaryCopiesSweeper(app).sweep()

    sent = [args for _, kind, args in fake_transport.requests if kind == "env.delete"]
    assert [args["expired"] for args in sent] == [True]
    kept = await TemporaryEnvironmentModel.get(environment_id="0c0b1e5e-0000-4000-8000-00000000c0b1")
    assert kept.ended_at is not None
    assert await TemporaryCopies().of_project(project.project_id) == {}
    assert await TemporaryCopies().expired() == []


async def test_a_week_later_the_name_goes_too(app, factory: Factory, fake_transport: FakeTransport) -> None:
    await expired_copy(factory, fake_transport, str(AgentCapability.STATUS_PAGES))
    await TemporaryCopiesSweeper(app).sweep()
    await TemporaryEnvironmentModel.filter(environment_id="0c0b1e5e-0000-4000-8000-00000000c0b1").update(
        ended_at=datetime.now(UTC) - timedelta(days=8)
    )

    await TemporaryCopiesSweeper(app).sweep()

    assert await TemporaryEnvironmentModel.all().count() == 0


async def test_a_server_without_status_pages_forgets_at_once(
    app, factory: Factory, fake_transport: FakeTransport
) -> None:
    await expired_copy(factory, fake_transport, "")

    await TemporaryCopiesSweeper(app).sweep()

    sent = [args for _, kind, args in fake_transport.requests if kind == "env.delete"]
    assert [args["expired"] for args in sent] == [False]
    assert await TemporaryEnvironmentModel.all().count() == 0
