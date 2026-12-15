"""A server's update hours are set from the panel, kept here and handed to its agent."""

from __future__ import annotations

from dooservice_transport.protocol.messages import AgentHeartbeat
from dooservice_transport.protocol.server_state import PlatformState
from dooservice_transport.protocol.update_schedule import UpdateSchedule, UpdateWindow
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import AGENT_NATS_KEY, Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport, FakeUsage
from dooservice_protocol.jobs import JobKind

LIMA = {
    "timezone": "America/Lima",
    "automatic": True,
    "maintenance_window": {"start_hour": 2, "end_hour": 5},
    "agent_window": None,
}
KNOWS_HOURS = "platform/1 schedule/1"


async def owned_server(factory: Factory) -> AgentModel:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=KNOWS_HOURS)
    return await AgentModel.get(id=agent.id)


async def test_the_owner_sets_the_hours_and_the_server_gets_them(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    agent = await owned_server(factory)

    response = await client.put(f"/api/v2/agents/{agent.id}/update-schedule", json=LIMA)

    assert response.status_code == 200
    assert response.json()["update_schedule"]["timezone"] == "America/Lima"
    assert response.json()["schedule_applied"] is False
    stored = (await AgentModel.get(id=agent.id)).update_schedule()
    assert stored == UpdateSchedule(timezone="America/Lima", maintenance_window=UpdateWindow(2, 5))
    [(_, kind, args)] = fake_transport.requests
    assert kind == str(JobKind.AGENT_SETTINGS)
    assert args["schedule"]["timezone"] == "America/Lima"


async def test_a_time_zone_nobody_knows_is_refused(client: AsyncClient, factory: Factory) -> None:
    agent = await owned_server(factory)
    unknown = {**LIMA, "timezone": "Mars/Olympus"}

    response = await client.put(f"/api/v2/agents/{agent.id}/update-schedule", json=unknown)

    assert response.status_code == 422
    assert response.json()["fields"] == [{"field": "timezone", "code": "invalid_time_zone"}]


async def test_an_empty_window_is_refused(client: AsyncClient, factory: Factory) -> None:
    agent = await owned_server(factory)
    empty = {**LIMA, "maintenance_window": {"start_hour": 9, "end_hour": 9}}

    response = await client.put(f"/api/v2/agents/{agent.id}/update-schedule", json=empty)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_window"


async def test_an_agent_window_from_an_older_panel_is_ignored(client: AsyncClient, factory: Factory) -> None:
    """The agent restarts once it runs nothing; there is one window, the maintenance one."""
    agent = await owned_server(factory)
    older = {**LIMA, "agent_window": {"start_hour": 9, "end_hour": 12}}

    response = await client.put(f"/api/v2/agents/{agent.id}/update-schedule", json=older)

    assert response.status_code == 200
    assert response.json()["update_schedule"]["agent_window"] is None


async def test_someone_outside_the_organization_cannot_set_them(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await factory.signed_in_user("stranger@example.com")

    response = await client.put(f"/api/v2/agents/{agent.id}/update-schedule", json=LIMA)

    assert response.status_code in (403, 404)
    assert (await AgentModel.get(id=agent.id)).update_timezone == ""


async def test_a_server_that_did_not_get_them_is_sent_them_again(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    await AgentModel.filter(agent_id="vps-1").update(update_timezone="America/Lima")
    platform = PlatformState(schedule=UpdateSchedule())
    beat = AgentHeartbeat(agent_id="vps-1", region="eu", capabilities=["platform/1", "schedule/1"], platform=platform)

    await listener.on_message(FakeMessage("agents.vps-1.heartbeat", msgspec.json.encode(beat)))
    await listener.settled()

    [(_, kind, args)] = fake_transport.requests
    assert kind == str(JobKind.AGENT_SETTINGS)
    assert args["schedule"]["timezone"] == "America/Lima"


async def test_an_agent_too_old_for_hours_is_not_told_them(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    await AgentModel.filter(agent_id="vps-1").update(update_timezone="America/Lima")
    beat = AgentHeartbeat(agent_id="vps-1", region="eu", capabilities=["platform/1"])

    await listener.on_message(FakeMessage("agents.vps-1.heartbeat", msgspec.json.encode(beat)))
    await listener.settled()

    assert fake_transport.requests == []
    assert (await AgentModel.get(agent_id="vps-1")).to_struct().platform.schedule is None


async def test_a_server_starts_in_the_time_zone_of_whoever_created_its_token(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    issued = await client.post(
        f"/api/v2/orgs/{organization.id}/agent-tokens", json={"label": "vps-lima", "timezone": "America/Lima"}
    )

    await client.post(
        "/api/v2/agents/enroll",
        json={"token": issued.json()["token"], "agent_id": "vps-1", "public_key": AGENT_NATS_KEY},
    )

    assert (await AgentModel.get(agent_id="vps-1")).update_timezone == "America/Lima"


async def test_a_token_with_an_unknown_time_zone_is_refused(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)

    issued = await client.post(f"/api/v2/orgs/{organization.id}/agent-tokens", json={"timezone": "Mars/Olympus"})

    assert issued.status_code == 422
    assert issued.json()["fields"] == [{"field": "timezone", "code": "invalid_time_zone"}]
