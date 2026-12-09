from __future__ import annotations

from dooservice_kernel.ports import Ports
from dooservice_transport.protocol.messages import AgentHeartbeat
from dooservice_transport.releases import AgentBinary, ReleaseManifest
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec
import pytest

from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.errors import AgentUpdateRequiredError
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.service import JobDispatcher
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport, FakeUsage
from dooservice_protocol.jobs import JobKind


def published(version: str = "1.85.0", min_version: str = "") -> ReleaseManifest:
    binary = AgentBinary(path=f"agent/{version}/dooservice-agent", sha256="0" * 64)
    return ReleaseManifest(version=version, binaries={"linux-amd64": binary}, min_version=min_version)


async def test_the_heartbeat_records_the_agents_version(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    heartbeat = AgentHeartbeat(agent_id="vps-1", region="eu", agent_version="1.85.0", update_failed="1.86.0")
    await listener.on_message(FakeMessage("agents.vps-1.heartbeat", msgspec.json.encode(heartbeat)))
    model = await AgentModel.get(agent_id="vps-1")
    assert model.agent_version == "1.85.0"
    assert model.update_failed == "1.86.0"


def test_the_configured_floor_only_raises_the_minimum() -> None:
    releases = AgentReleases(AgentsConfig(releases_url="", min_version="1.80.0"))
    assert releases.min_version == "1.80.0"
    releases.current = published(min_version="1.84.0")
    assert releases.min_version == "1.84.0"
    releases.current = published(min_version="1.70.0")
    assert releases.min_version == "1.80.0"


async def test_an_agent_below_the_minimum_gets_only_its_update(app: FastAPI, factory: Factory) -> None:
    releases = AgentReleases(AgentsConfig(releases_url=""))
    releases.current = published(min_version="1.85.0")
    transport = FakeTransport()
    dispatcher = JobDispatcher(transport, JobRepository(), releases)
    agent = await factory.agent(name="old")
    await AgentModel.filter(id=agent.id).update(agent_version="1.84.0")

    with pytest.raises(AgentUpdateRequiredError):
        await dispatcher.dispatch(agent.id, agent.agent_id, str(JobKind.BACKUP_CREATE), {}, None)
    await dispatcher.dispatch(agent.id, agent.agent_id, str(JobKind.AGENT_UPDATE), {}, None)

    assert [kind for _, kind, _ in transport.dispatches] == [str(JobKind.AGENT_UPDATE)]


async def test_an_agent_on_the_minimum_works_as_usual(app: FastAPI, factory: Factory) -> None:
    releases = AgentReleases(AgentsConfig(releases_url=""))
    releases.current = published(min_version="1.85.0")
    transport = FakeTransport()
    agent = await factory.agent(name="current")
    await AgentModel.filter(id=agent.id).update(agent_version="1.85.0")

    await JobDispatcher(transport, JobRepository(), releases).dispatch(
        agent.id, agent.agent_id, str(JobKind.BACKUP_CREATE), {}, None
    )
    assert len(transport.dispatches) == 1


async def test_the_server_list_says_which_agents_are_behind(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    behind = await factory.agent(name="behind", owner_org_id=organization.id)
    await AgentModel.filter(id=behind.id).update(agent_version="1.84.0")
    Ports.of(app).get(AgentReleases).current = published("1.86.0", min_version="1.85.0")

    response = await client.get("/api/v2/agents", params={"org_id": str(organization.id)})

    server = response.json()[0]
    assert server["agent_version"] == "1.84.0"
    assert server["latest_version"] == "1.86.0"
    assert server["update_available"] is True
    assert server["update_required"] is True


async def test_an_admin_asks_a_server_to_update_now(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(agent_version="1.85.0")
    Ports.of(app).get(AgentReleases).current = published("1.86.0")

    response = await client.post(f"/api/v2/agents/{agent.id}/update")

    assert response.status_code == 200
    assert response.json()["to_version"] == "1.86.0"
    assert fake_transport.dispatches[-1][1] == str(JobKind.AGENT_UPDATE)


async def test_someone_outside_the_organization_cannot_update_its_server(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await factory.signed_in_user("stranger@example.com")

    response = await client.post(f"/api/v2/agents/{agent.id}/update")

    assert response.status_code in (403, 404)
    assert fake_transport.dispatches == []


async def test_a_server_already_updating_is_not_asked_twice(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """A second click, another tab or another admin: the update is already on its way."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(agent_version="1.85.0")
    Ports.of(app).get(AgentReleases).current = published("1.86.0")

    first = await client.post(f"/api/v2/agents/{agent.id}/update")
    second = await client.post(f"/api/v2/agents/{agent.id}/update")

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["code"] == "agent_update_in_progress"
    assert [kind for _, kind, _ in fake_transport.dispatches].count(str(JobKind.AGENT_UPDATE)) == 1
