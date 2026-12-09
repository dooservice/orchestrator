"""Looking at one organization at a time."""

from __future__ import annotations

import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.testing.factories import Factory


async def test_projects_are_narrowed_to_the_organization_asked_for(client: AsyncClient, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    first = await factory.org(user, name="first")
    second = await factory.org(user, name="second")
    agent = await factory.agent()
    here = await factory.project(user, agent, name="here", org_id=first.id)
    await factory.project(user, agent, name="there", org_id=second.id)

    listed = await client.get("/api/v2/projects", params={"org_id": str(first.id)})
    assert [entry["id"] for entry in listed.json()] == [str(here.project_id)]


async def test_asking_for_someone_elses_organization_returns_nothing(client: AsyncClient, factory: Factory) -> None:
    """The filter narrows what the caller already reaches; it never widens it, so it
    cannot be used to look into an organization they are not in."""
    stranger = await factory.user("stranger@example.com")
    theirs = await factory.org(stranger, name="theirs")
    agent = await factory.agent()
    await factory.project(stranger, agent, org_id=theirs.id)

    await factory.signed_in_user("nosy@example.com")
    listed = await client.get("/api/v2/projects", params={"org_id": str(theirs.id)})
    assert listed.json() == []


async def test_an_unknown_organization_is_simply_empty(client: AsyncClient, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent()
    await factory.project(user, agent, org_id=organization.id)

    listed = await client.get("/api/v2/projects", params={"org_id": str(uuid.uuid4())})
    assert listed.json() == []


async def test_the_filter_keeps_what_the_organization_route_grants(client: AsyncClient, factory: Factory) -> None:
    """A project someone reaches only by running the organization still shows up when
    that organization is the one selected."""
    creator = await factory.user("creator@example.com")
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    await factory.org_member(organization, creator, OrgRole.VIEWER)
    agent = await factory.agent()
    project = await factory.project(creator, agent, org_id=organization.id)

    listed = await client.get("/api/v2/projects", params={"org_id": str(organization.id)})
    assert [entry["id"] for entry in listed.json()] == [str(project.project_id)]
