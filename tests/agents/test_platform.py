"""Where each server is on its way to the platform, and what the rollout learns from it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_kernel.ports import Ports
from dooservice_transport.protocol.messages import AgentHeartbeat
from dooservice_transport.protocol.server_state import ComponentState, PlatformState
from dooservice_transport.releases import AgentBinary, ReleaseManifest, Ring
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.domain import AgentPlatform, ComponentReport
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.fleet import FleetReport
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport, FakeUsage
from dooservice_protocol import AgentCapability
from dooservice_protocol.jobs import JobKind

TOKEN = "rollout-secret"


def published(platform: str = "2026.10.09.0300", **fields: object) -> ReleaseManifest:
    binary = AgentBinary(path="agent/1.88.0/dooservice-agent", sha256="0" * 64)
    manifest = ReleaseManifest(version="1.88.0", binaries={"linux-amd64": binary}, platform=platform)
    return msgspec.structs.replace(manifest, **fields)


async def beat(listener: HeartbeatListener, agent_id: str, platform: PlatformState) -> None:
    heartbeat = AgentHeartbeat(
        agent_id=agent_id, region="eu", capabilities=[AgentCapability.PLATFORM], platform=platform
    )
    message = FakeMessage(f"agents.{agent_id}.heartbeat", msgspec.json.encode(heartbeat))
    await listener.on_message(message)


async def test_the_heartbeat_keeps_where_the_server_is(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    report = PlatformState(
        applied="2026.10.01.0300",
        target="2026.10.09.0300",
        failed_step="traefik",
        components={"traefik": ComponentState(running="abc", current=False, healthy=True)},
        environments_pending_image=["e1"],
    )
    await beat(listener, "vps-1", report)
    agent = await AgentRepository().find_by_agent_id("vps-1")
    assert agent is not None
    assert agent.platform.failed_step == "traefik"
    assert agent.platform.components["traefik"].current is False
    assert agent.platform.environments_pending_image == ["e1"]


async def test_a_server_that_heard_otherwise_is_told_its_settings(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    agent = await AgentRepository().ensure_registered("vps-2")
    await AgentModel.filter(id=agent.id).update(early_updates=True)
    await beat(listener, "vps-2", PlatformState(early=False))
    await beat(listener, "vps-2", PlatformState(early=False))
    settings = [request for request in fake_transport.requests if request[1] == str(JobKind.AGENT_SETTINGS)]
    assert settings == [("vps-2", str(JobKind.AGENT_SETTINGS), {"early_updates": True})]


async def test_an_admin_puts_a_server_in_the_early_ring(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=AgentCapability.PLATFORM)

    response = await client.put(f"/api/v2/agents/{agent.id}/early-updates", json={"early_updates": True})

    assert response.status_code == 200
    assert response.json()["early_updates"] is True
    assert fake_transport.requests[-1][1] == str(JobKind.AGENT_SETTINGS)


async def test_the_rollout_needs_its_token(app: FastAPI, client: AsyncClient) -> None:
    app.state.config.section(AgentsConfig).rollout_token = TOKEN
    assert (await client.get("/api/v2/platform/rollout/2026.10.09.0300")).status_code == 401
    wrong = await client.get("/api/v2/platform/rollout/x", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401


async def test_the_rollout_sees_a_server_that_put_a_step_back(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    app.state.config.section(AgentsConfig).rollout_token = TOKEN
    Ports.of(app).get(AgentReleases).current = published(ring=Ring.CANARY, canary=["canary-1", "canary-2"])
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    for name, report in (
        ("canary-1", AgentPlatform(applied="2026.10.09.0300", target="2026.10.09.0300")),
        ("canary-2", AgentPlatform(target="2026.10.09.0300", failed_step="pgdog")),
        ("elsewhere", AgentPlatform(failed_step="traefik")),
    ):
        agent = await factory.agent(name=name, owner_org_id=organization.id)
        await AgentModel.filter(id=agent.id).update(agent_id=name, platform=msgspec.json.encode(report).decode())

    response = await client.get(
        "/api/v2/platform/rollout/2026.10.09.0300", headers={"Authorization": f"Bearer {TOKEN}"}
    )

    figures = response.json()
    assert figures["reached"] == 2
    assert figures["applied"] == 1
    assert figures["failed"] == ["canary-2"]
    assert figures["silent"] == 0


def test_a_platform_is_dated_by_when_it_was_made() -> None:
    made = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    named_now = ReleaseManifest(version="1.0.0", binaries={}, platform="2026.10.3", platform_at=made)
    named_before = ReleaseManifest(version="1.0.0", binaries={}, platform="2026.10.09.0300")

    days = AgentPlatform.days_since(named_now)
    assert days is not None
    assert days > 7
    assert named_before.made_at() == datetime(2026, 10, 9, 3, 0, tzinfo=UTC)
    assert AgentPlatform.days_since(ReleaseManifest(version="1.0.0", binaries={}, platform="2026.10.3")) is None


async def test_the_fleet_report_says_who_is_behind_and_why(app: FastAPI, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    report = AgentPlatform(applied="2026.10.01.0300", state="blocked", blocked_by="disk: 2.0 GB free, 5 GB needed")
    encoded = msgspec.json.encode(report).decode()
    await AgentModel.filter(id=agent.id).update(platform=encoded, last_seen=datetime.now(UTC))

    lines = FleetReport(published(rollout_percent=100)).lines(await AgentRepository().list_all())

    assert lines[0].startswith("Platform 2026.10.09.0300")
    assert "blocked" in lines[-1]
    assert "disk: 2.0 GB free" in lines[-1]


async def test_an_agent_that_knows_no_platforms_is_not_called_up_to_date(
    app: FastAPI, fake_transport: FakeTransport
) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("old-1")
    heartbeat = AgentHeartbeat(agent_id="old-1", region="eu")
    await listener.on_message(FakeMessage("agents.old-1.heartbeat", msgspec.json.encode(heartbeat)))
    agent = await AgentRepository().find_by_agent_id("old-1")
    assert agent is not None
    assert agent.platform.state == ""


async def test_the_fleet_report_lists_what_each_server_runs(app: FastAPI, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    report = AgentPlatform(
        adopted="2026.10.10.0900",
        components={"postgres": ComponentReport(revision="16-20261010"), "traefik": ComponentReport(revision="latest")},
        environment_revisions={"e1": "18.0-20261010", "e2": "18.0-20261010", "e3": "18.0"},
    )
    encoded = msgspec.json.encode(report).decode()
    await AgentModel.filter(id=agent.id).update(platform=encoded, last_seen=datetime.now(UTC))

    lines = FleetReport(published(rollout_percent=100)).lines(await AgentRepository().list_all())

    assert "2026.10.10.0900" in lines[-2]
    expected = ["postgres", "16-20261010", "traefik", "latest", "odoo", "18.0", "x1", "odoo", "18.0-20261010", "x2"]
    assert lines[-1].split() == expected
