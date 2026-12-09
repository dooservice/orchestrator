"""A server is not updated in the middle of a job, a job its agent dropped does not run for
ever, a failed clone gives its name back, and the organization keeps every job."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_transport.protocol.messages import AgentHeartbeat, JobFailed
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeOutcomes, FakeTransport, FakeUsage
from dooservice_protocol.jobs import JobKind


class Names(NullPlatformDomains):
    def __init__(self) -> None:
        self.retracted: list[str] = []

    async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str:
        if owner_kind != HostnameOwner.ENVIRONMENT:
            return ""
        self.retracted.append(owner_id)
        return f"{owner_id}.example.com"


async def running_job(agent_pk: uuid.UUID, kind: str, minutes_ago: int, environment_id: str = "") -> uuid.UUID:
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent_pk, None, kind, environment_id)
    await JobModel.filter(id=job_id).update(
        status="running", created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago)
    )
    return job_id


async def heartbeat(listener: HeartbeatListener, uptime: int, running: list[str] | None) -> None:
    beat = AgentHeartbeat(agent_id="vps-1", region="eu", uptime_seconds=uptime, running_jobs=running)
    await listener.on_message(FakeMessage("agents.vps-1.heartbeat", msgspec.json.encode(beat)))


async def test_a_server_running_a_job_is_not_updated(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(agent_version="1.95.0")
    await running_job(agent.id, str(JobKind.ENV_CLONE), minutes_ago=1)

    response = await client.post(f"/api/v2/agents/{agent.id}/update")

    assert response.status_code == 409
    assert response.json()["code"] == "agent_busy"
    assert response.json()["params"] == {"count": 1}
    assert fake_transport.dispatches == []


async def test_a_job_the_restarted_agent_no_longer_runs_is_failed(app: FastAPI, fake_transport: FakeTransport) -> None:
    names = Names()
    listener = HeartbeatListener(fake_transport, AgentRepository(), FakeUsage(), names, room=AgentCapacity())
    agent = await AgentRepository().ensure_registered("vps-1")
    environment_id = str(uuid.uuid4())
    clone = await running_job(agent.id, str(JobKind.ENV_CLONE), minutes_ago=10, environment_id=environment_id)
    still_running = await running_job(agent.id, str(JobKind.BACKUP_CREATE), minutes_ago=10)
    just_started = await running_job(agent.id, str(JobKind.GIT_PULL), minutes_ago=0)

    await heartbeat(listener, uptime=60, running=[str(still_running)])

    assert (await JobModel.get(id=clone)).status == "failed"
    assert (await JobModel.get(id=still_running)).status == "running"
    assert (await JobModel.get(id=just_started)).status == "running"
    assert names.retracted == [environment_id]


async def test_an_agent_that_does_not_list_its_jobs_is_not_judged(app: FastAPI, fake_transport: FakeTransport) -> None:
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    agent = await AgentRepository().ensure_registered("vps-1")
    clone = await running_job(agent.id, str(JobKind.ENV_CLONE), minutes_ago=10)

    await heartbeat(listener, uptime=60, running=None)

    assert (await JobModel.get(id=clone)).status == "running"


async def test_a_failed_clone_gives_its_name_back(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    names = Names()
    agent = await factory.agent()
    environment_id = str(uuid.uuid4())
    job_id = await running_job(agent.id, str(JobKind.ENV_CLONE), minutes_ago=1, environment_id=environment_id)
    message = FakeMessage.of(
        f"results.{job_id}.{agent.agent_id}.failed", JobFailed(job_id=str(job_id), error="load failed")
    )

    await ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        domains=names,
        outcomes=FakeOutcomes(),
    ).on_message(message)

    assert (await JobModel.get(id=job_id)).status == "failed"
    assert names.retracted == [environment_id]


async def test_the_organization_sees_every_job_of_its_servers(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    ours = await factory.agent(name="ours", owner_org_id=organization.id)
    theirs = await factory.agent(name="theirs")
    finished = await running_job(ours.id, str(JobKind.ENV_CLONE), minutes_ago=90)
    await JobModel.filter(id=finished).update(status="failed", user_id=owner.id, error="boom")
    await running_job(theirs.id, str(JobKind.ENV_CLONE), minutes_ago=5)

    response = await client.get("/api/v2/jobs/history", params={"org_id": str(organization.id)})

    assert response.status_code == 200
    [job] = response.json()["items"]
    assert (job["id"], job["status"], job["agent_name"]) == (str(finished), "failed", "ours")
    assert job["requested_by"] == "owner"
    completed_only = await client.get(
        "/api/v2/jobs/history", params={"org_id": str(organization.id), "status": "completed"}
    )
    assert completed_only.json() == {"items": [], "next_before": None}


async def test_the_history_walks_back_page_by_page_without_skipping_a_job(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    ours = await factory.agent(name="ours", owner_org_id=organization.id)
    created = [await running_job(ours.id, str(JobKind.ENV_CLONE), minutes_ago=10) for _ in range(3)]
    await JobModel.filter(id__in=created).update(created_at=datetime.now(UTC) - timedelta(minutes=10))

    seen: list[str] = []
    before: str | None = None
    for _ in range(3):
        params = {"org_id": str(organization.id), "limit": "2", **({"before": before} if before else {})}
        page = (await client.get("/api/v2/jobs/history", params=params)).json()
        seen.extend(job["id"] for job in page["items"])
        before = page["next_before"]
        if before is None:
            break

    assert sorted(seen) == sorted(str(job_id) for job_id in created)
    unreadable = await client.get("/api/v2/jobs/history", params={"org_id": str(organization.id), "before": "nope"})
    assert unreadable.status_code == 400


async def test_someone_outside_the_organization_sees_no_history(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    await factory.signed_in_user("stranger@example.com")

    response = await client.get("/api/v2/jobs/history", params={"org_id": str(organization.id)})

    assert response.status_code in (403, 404)


async def test_an_agent_that_reports_no_version_is_not_asked_to_update(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="local", owner_org_id=organization.id, agent_version="")

    response = await client.post(f"/api/v2/agents/{agent.id}/update")

    assert response.status_code == 409
    assert response.json()["code"] == "agent_cannot_update"
    assert fake_transport.dispatches == []
