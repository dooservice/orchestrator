"""An environment that took its new image now shows it on its server as soon as the job ends.

The heartbeat measures every container each half minute; the job's own result is written
before the job reads as completed, so the screen that reloads on «done» finds the new image.
"""

from __future__ import annotations

import json
import uuid

from dooservice_transport.protocol.messages import JobCompleted
from fastapi import FastAPI

from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeOutcomes, FakeTransport

PLATFORM = {
    "adopted": "2026.10.25",
    "odoo_revisions": {"19.0": "19.0-20261015-2"},
    "environment_revisions": {"prod": "19.0-20261015", "dev": "19.0-20261010"},
    "environments_pending_image": ["prod", "dev"],
}


async def renewed(app: FastAPI, factory: Factory, fake_transport: FakeTransport, revision: str) -> dict:
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(platform=json.dumps(PLATFORM))
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent.id, None, "env.renew_image")
    result = {"environment_id": "prod", "renewed": True, "revision": revision}

    await ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    ).on_message(
        FakeMessage.of(f"results.{job_id}.{agent.agent_id}.completed", JobCompleted(job_id=str(job_id), result=result))
    )

    return json.loads((await AgentModel.get(id=agent.id)).platform)


async def test_the_new_image_shows_as_soon_as_the_job_ends(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    platform = await renewed(app, factory, fake_transport, "19.0-20261015-2")

    assert platform["environment_revisions"] == {"prod": "19.0-20261015-2", "dev": "19.0-20261010"}
    assert platform["environments_pending_image"] == ["dev"]


async def test_an_environment_left_on_its_old_image_stays_pending(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    platform = await renewed(app, factory, fake_transport, "19.0-20261015")

    assert platform["environment_revisions"]["prod"] == "19.0-20261015"
    assert platform["environments_pending_image"] == ["prod", "dev"]
