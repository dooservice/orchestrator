"""«Apply now» for an environment's image is started once: asked again while it runs, from
another tab or by somebody else, it is refused instead of recreating the container twice."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability

from .test_environments import ENV, setup


async def test_a_second_apply_now_waits_for_the_first(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    await AgentModel.filter(id=project.agent_id).update(announced_capabilities=str(AgentCapability.PLATFORM))
    path = f"/api/v2/projects/{project.project_id}/environments/{ENV}/actions/renew-image"

    first = await client.post(path)
    second = await client.post(path)

    assert first.status_code == 202, first.text
    assert second.status_code == 409
    assert second.json()["code"] == "image_renewal_busy"
    assert [kind for _, kind, _ in fake_transport.dispatches] == ["env.renew_image"]
