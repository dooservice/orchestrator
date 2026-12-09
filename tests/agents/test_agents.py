from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_transport.protocol.messages import AgentHeartbeat
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.agents.constants import AGENT_OFFLINE_AFTER_SECONDS
from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.enrolment.enrollments import StaleEnrollmentSweeper
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport, FakeUsage


def heartbeat_message(agent_id: str, region: str = "eu") -> FakeMessage:
    heartbeat = AgentHeartbeat(
        agent_id=agent_id,
        region=region,
        server_ip="203.0.113.10",
        uptime_seconds=120,
        cpu_percent=12.5,
        mem_percent=40.0,
    )
    return FakeMessage(f"agents.{agent_id}.heartbeat", msgspec.json.encode(heartbeat))


async def test_heartbeat_upserts_agent_online(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_message("vps-1"))

    model = await AgentModel.get(agent_id="vps-1")
    assert model.to_struct().online is True
    assert model.region == "eu"
    assert model.server_ip == "203.0.113.10"
    assert model.cpu_percent == 12.5
    assert model.ownership == AgentOwnership.UNCLAIMED
    assert model.owner_org_id is None

    await listener.on_message(FakeMessage("agents.x.heartbeat", b"not-json"))


async def test_a_heartbeat_that_names_another_agent_changes_nothing(
    app: FastAPI, fake_transport: FakeTransport
) -> None:
    """NATS lets an agent publish only on its own subject; the body can say anything."""
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("victim")
    await AgentRepository().ensure_registered("intruder")
    forged = heartbeat_message("victim")
    forged.subject = "agents.intruder.heartbeat"

    await listener.on_message(forged)

    victim = await AgentModel.get(agent_id="victim")
    assert victim.server_ip != "203.0.113.10"
    assert victim.last_seen is None


async def test_a_heartbeat_never_makes_an_agent(app: FastAPI, fake_transport: FakeTransport) -> None:
    """Rows are made by enrolling; a deleted server does not come back by sending one."""
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )

    await listener.on_message(heartbeat_message("never-enrolled"))

    assert await AgentModel.get_or_none(agent_id="never-enrolled") is None


async def test_being_online_is_a_question_about_the_clock(app: FastAPI, factory: Factory) -> None:
    """Not a stored flag refreshed by a sweep. It was one, and the two timers that
    maintained it and read it could disagree: a machine gone for two minutes still
    read as up because nothing had got round to saying otherwise.

    A server that has never reported is not offline, it is new — those are told apart
    because only one of them is worth mailing somebody about.
    """
    fresh = await factory.agent(name="fresh")
    stale = await factory.agent(name="stale")
    await AgentModel.filter(id=stale.id).update(last_seen=datetime.now(UTC) - timedelta(seconds=300))
    never = await factory.agent(name="never")
    await AgentModel.filter(id=never.id).update(last_seen=None)

    assert (await AgentModel.get(id=fresh.id)).to_struct().online is True
    assert (await AgentModel.get(id=stale.id)).to_struct().online is False
    assert (await AgentModel.get(id=never.id)).to_struct().online is False


async def test_a_machine_is_offline_the_moment_it_is(app: FastAPI, factory: Factory) -> None:
    """The point of deriving it: no sweep stands between the last heartbeat going
    missing and the answer changing."""
    agent = await factory.agent(name="geo-1")
    assert (await AgentModel.get(id=agent.id)).to_struct().online is True

    await AgentModel.filter(id=agent.id).update(
        last_seen=datetime.now(UTC) - timedelta(seconds=AGENT_OFFLINE_AFTER_SECONDS + 1)
    )

    assert (await AgentModel.get(id=agent.id)).to_struct().online is False


async def test_a_server_nobody_owns_is_nobodys_to_see(client: AsyncClient, factory: Factory) -> None:
    """It is registered and reachable and has no organization. Showing it to whoever
    asks would hand out a hostname and its telemetry on the strength of being signed
    in — it becomes visible when a token says whose it is."""
    user = await factory.signed_in_user("user@example.com")
    organization = await factory.org(user)
    await factory.agent(region="us", ownership=AgentOwnership.UNCLAIMED)

    response = await client.get("/api/v2/agents", params={"org_id": str(organization.id)})
    assert response.status_code == 200
    assert response.json() == []


async def test_agent_list_includes_the_orgs_own_servers(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    mine = await factory.agent(
        region="us", ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id, name="mine"
    )
    await factory.agent(region="us", ownership=AgentOwnership.DEDICATED, owner_org_id=uuid.uuid4(), name="theirs")

    response = await client.get("/api/v2/agents", params={"org_id": str(organization.id)})
    assert response.status_code == 200
    assert [entry["id"] for entry in response.json()] == [str(mine.id)]


async def test_a_pool_agent_cannot_be_deleted_over_the_api(client: AsyncClient, factory: Factory) -> None:
    """404, not 403: a customer has no business learning that a machine they cannot
    touch exists. Removing one is an operator's job, done on the server."""
    await factory.signed_in_user("user@example.com")
    agent = await factory.agent(region="eu")

    response = await client.delete(f"/api/v2/agents/{agent.id}")
    assert response.status_code == 404
    assert await AgentModel.get_or_none(id=agent.id) is not None


async def test_org_admin_deletes_its_own_dedicated_agent(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(region="eu", ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)

    response = await client.delete(f"/api/v2/agents/{agent.id}")
    assert response.status_code == 200
    assert await AgentModel.get_or_none(id=agent.id) is None


async def test_dedicated_agent_of_another_org_is_not_deletable(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("outsider@example.com")
    agent = await factory.agent(region="eu", ownership=AgentOwnership.DEDICATED, owner_org_id=uuid.uuid4())

    response = await client.delete(f"/api/v2/agents/{agent.id}")
    assert response.status_code == 404
    assert response.json()["code"] == "org_not_found"


async def test_finished_work_does_not_keep_a_server_in_the_registry(client: AsyncClient, factory: Factory) -> None:
    """A job row is a log line. It used to refuse the delete with "still hosts
    projects" — untrue, and it sent you looking for projects that were not there."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await JobModel.create(agent_id=agent.id, kind="env.provision", status="completed")

    response = await client.delete(f"/api/v2/agents/{agent.id}")
    assert response.status_code == 200
    assert await AgentModel.get_or_none(id=agent.id) is None
    assert await JobModel.filter(agent_id=agent.id).count() == 0


async def test_nobody_removes_an_unclaimed_agent_by_hand(client: AsyncClient, factory: Factory) -> None:
    """It belongs to no organization, so no user may remove it; the daily sweep does."""
    await factory.signed_in_user("stale@example.com")
    agent = await factory.agent(ownership=AgentOwnership.UNCLAIMED)
    await AgentModel.filter(id=agent.id).update(registered_at=datetime.now(UTC) - timedelta(hours=30), last_seen=None)

    refused = await client.delete(f"/api/v2/agents/{agent.id}")

    assert refused.status_code == 404
    assert await AgentModel.get_or_none(id=agent.id) is not None


async def test_the_daily_sweep_retires_one_that_never_reported_and_leaves_a_fresh_one(
    client: AsyncClient, factory: Factory
) -> None:
    """An enrolment that never finished goes after a day; one still installing stays."""
    stale = await factory.agent(ownership=AgentOwnership.UNCLAIMED)
    fresh = await factory.agent(ownership=AgentOwnership.UNCLAIMED)
    await AgentModel.filter(id=stale.id).update(registered_at=datetime.now(UTC) - timedelta(hours=30), last_seen=None)

    retired = await StaleEnrollmentSweeper(Retractions()).sweep()

    assert retired == 1
    assert await AgentModel.get_or_none(id=stale.id) is None
    assert await AgentModel.get_or_none(id=fresh.id) is not None


class Retractions:
    async def retract_agent(self, agent_pk) -> list[str]:
        return []
