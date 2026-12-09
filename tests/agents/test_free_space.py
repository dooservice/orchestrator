"""Freeing the disk gitd's copies of repositories take, from the server's page."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol.jobs import JobKind


async def test_an_admin_frees_the_copies_nobody_uses(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    fake_transport.replies[str(JobKind.GITD_FREE_SPACE)] = {"retired": 2, "freed_bytes": 300_000_000}

    response = await client.post(f"/api/v2/agents/{agent.id}/gitd/free-space", json={"unused_days": 15})

    assert response.status_code == 200, response.text
    assert response.json() == {"retired": 2, "freed_bytes": 300_000_000}
    assert fake_transport.requests[-1][1:] == (str(JobKind.GITD_FREE_SPACE), {"unused_days": 15})


async def test_only_fifteen_to_thirty_days_are_offered(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)

    response = await client.post(f"/api/v2/agents/{agent.id}/gitd/free-space", json={"unused_days": 1})

    assert response.status_code == 422
    assert fake_transport.requests == []


async def test_someone_outside_the_organization_cannot_free_its_space(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(name="srv", owner_org_id=organization.id)
    await factory.signed_in_user("stranger@example.com")

    response = await client.post(f"/api/v2/agents/{agent.id}/gitd/free-space", json={"unused_days": 30})

    assert response.status_code in (403, 404)
    assert fake_transport.requests == []
