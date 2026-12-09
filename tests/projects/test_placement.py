"""Which server a new project lands on, now that every server belongs to somebody.

There is nothing left to choose: the customer names the machine they brought, and this
checks that it is theirs and that it is up. What is worth pinning is what happens when
it is neither.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.projects.models import ProjectAgentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def create_project(client: AsyncClient, transport: FakeTransport, **overrides: object) -> dict:
    project_id = uuid.uuid4()
    transport.replies["project.create"] = {"project_id": str(project_id), "public_key": None}
    payload = {
        "name": f"shop-{project_id.hex[:6]}",
        "odoo_version": "19.0",
        "admin_password": "a-long-password",
        **overrides,
    }
    response = await client.post("/api/v2/projects", json=payload)
    return {"status": response.status_code, "body": response.json()}


async def test_a_project_lands_on_the_server_it_named(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    mine = await factory.agent(region="us", name="mine", owner_org_id=organization.id)

    created = await create_project(client, fake_transport, org_id=str(organization.id), agent_pk=str(mine.id))

    assert created["status"] == 201
    assert created["body"]["agent_pk"] == str(mine.id)
    mapping = await ProjectAgentModel.get(project_id=uuid.UUID(created["body"]["project_id"]))
    assert mapping.region == "us"
    assert mapping.org_id == organization.id


async def test_a_project_without_a_server_is_refused_before_anything_runs(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """There is nowhere for the platform to put it. Choosing one for them would mean
    running their work on hardware they did not bring and cannot see."""
    await factory.signed_in_user("owner@example.com")
    await factory.agent(region="eu")

    created = await create_project(client, fake_transport)

    assert created["status"] == 422


async def test_another_orgs_server_cannot_be_chosen(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    theirs = await factory.agent(region="eu", owner_org_id=uuid.uuid4())

    created = await create_project(client, fake_transport, org_id=str(organization.id), agent_pk=str(theirs.id))

    assert created["status"] == 403
    assert created["body"]["code"] == "agent_not_usable"


async def test_an_unclaimed_agent_hosts_nothing(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """It is registered and reachable and nobody owns it. Until a token says whose it
    is, placing work on it would be placing work on a stranger's machine."""
    await factory.signed_in_user("owner@example.com")
    stranger = await factory.agent(region="eu", ownership=AgentOwnership.UNCLAIMED)

    created = await create_project(client, fake_transport, agent_pk=str(stranger.id))

    assert created["status"] == 403
    assert created["body"]["code"] == "agent_not_usable"


async def test_an_offline_server_is_refused(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    sleeping = await factory.agent(region="eu", online=False, owner_org_id=organization.id)

    created = await create_project(client, fake_transport, org_id=str(organization.id), agent_pk=str(sleeping.id))

    assert created["status"] == 503
    assert created["body"]["code"] == "agent_offline"


async def test_placement_options_are_the_organizations_own_servers(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    await factory.agent(region="us", ownership=AgentOwnership.UNCLAIMED, name="stranger")
    await factory.agent(region="eu", owner_org_id=uuid.uuid4(), name="somebody-elses")
    mine = await factory.agent(region="us", owner_org_id=organization.id, name="mine")

    response = await client.get("/api/v2/placement-options", params={"org_id": str(organization.id)})

    assert response.status_code == 200
    assert [entry["id"] for entry in response.json()["agents"]] == [str(mine.id)]
