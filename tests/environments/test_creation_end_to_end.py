"""Creating an environment from the panel to the list, with only the agent faked.

The request dispatches a job; the agent's result comes back through the listener that reads
results; the list then shows the environment by the name the agent gave it, even with the
server away, from what the orchestrator kept.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_kernel.ports import Ports
from dooservice_transport.protocol.messages import JobCompleted
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.ports import JobOutcomePort
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport


async def test_a_created_environment_reaches_the_list_once_its_job_completes(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    project = await factory.project(owner, agent, name="shop", org_id=organization.id)
    fake_transport.replies["query.environments"] = {"environments": []}
    environments = f"/api/v2/projects/{project.project_id}/environments"

    created = await client.post(environments, json={})

    assert created.status_code == 202, created.text
    job_id, environment_id = created.json()["job_id"], created.json()["environment_id"]
    sent_to, kind, args = fake_transport.dispatches[-1]
    assert (sent_to, kind, args["environment_id"]) == (agent.agent_id, "env.provision", environment_id)
    assert (await client.get(f"/api/v2/jobs/{job_id}")).json()["status"] == "queued"

    await AgentModel.filter(id=agent.id).update(last_seen=datetime.now(UTC) - timedelta(hours=2))
    assert (await client.get(environments)).json()["environments"] == []

    listener = ResultsListener(
        Ports.of(app).get(JobTransport),
        JobRepository(),
        AgentRepository(),
        outcomes=Ports.of(app).get(JobOutcomePort),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
    )
    result = JobCompleted(job_id=job_id, result={"environment_id": environment_id, "name": "shop-dev"})
    message = FakeMessage.of(f"results.{job_id}.{agent.agent_id}.completed", result)
    await listener.on_message(message)

    assert message.acked
    assert (await client.get(f"/api/v2/jobs/{job_id}")).json()["status"] == "completed"
    listed = (await client.get(environments)).json()
    assert listed["stale"] is True
    assert [(each["id"], each["name"], each["runtime_state"]) for each in listed["environments"]] == [
        (environment_id, "shop-dev", "running")
    ]
