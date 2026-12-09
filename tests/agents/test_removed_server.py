"""A server removed takes its queue, its public page and its certificate with it, so the
machine claimed again starts clean instead of fighting its old connection for the queue."""

from __future__ import annotations

from datetime import UTC, datetime

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.certificates.models import AgentCertificateModel
from dooservice_orchestrator.modules.status_pages.models import StatusPageModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def test_removing_a_server_clears_what_hangs_from_it(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await StatusPageModel.create(agent_pk=agent.id, slug="abc123", title="Acme")
    await AgentCertificateModel.create(agent_pk=agent.id, domains="[]", certificate="", expires_at=datetime.now(UTC))

    response = await client.delete(f"/api/v2/agents/{agent.id}")

    assert response.status_code == 200
    assert fake_transport.forgotten_agents == [agent.agent_id]
    assert await StatusPageModel.filter(agent_pk=agent.id).count() == 0
    assert await AgentCertificateModel.filter(agent_pk=agent.id).count() == 0
