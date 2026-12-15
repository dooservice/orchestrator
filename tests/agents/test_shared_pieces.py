"""«Apply now» for a server's shared containers: its admins ask, the agent is sent one job,
and a second click while it runs is refused rather than sent again."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability


async def server(factory: Factory, capabilities: str):
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=capabilities)
    return agent


async def test_the_shared_containers_are_asked_for_once(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    agent = await server(factory, str(AgentCapability.APPLY_SHARED))

    first = await client.post(f"/api/v2/agents/{agent.id}/platform/apply-shared")
    second = await client.post(f"/api/v2/agents/{agent.id}/platform/apply-shared")

    assert first.status_code == 200, first.text
    assert [kind for _, kind, _ in fake_transport.dispatches] == ["platform.apply_shared"]
    assert second.status_code == 409
    assert second.json()["code"] == "shared_apply_busy"


async def test_an_older_agent_is_told_to_update(client: AsyncClient, factory: Factory) -> None:
    agent = await server(factory, "")

    response = await client.post(f"/api/v2/agents/{agent.id}/platform/apply-shared")

    assert response.status_code == 409
    assert response.json()["code"] == "shared_apply_unavailable"
