"""A restart goes only to a server whose agent knows `env.restart`; an older one is refused."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability

from .test_environments import ENV, setup


async def test_restart_is_sent_only_to_an_agent_that_announces_it(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    path = f"/api/v2/projects/{project.project_id}/environments/{ENV}/actions/restart"

    refused = await client.post(path)
    await AgentModel.filter(id=project.agent_id).update(announced_capabilities=str(AgentCapability.ENV_RESTART))
    sent = await client.post(path)

    assert refused.status_code == 409
    assert refused.json()["code"] == "restart_unsupported"
    assert sent.status_code == 202, sent.text
    assert [kind for _, kind, _ in fake_transport.dispatches] == ["env.restart"]
