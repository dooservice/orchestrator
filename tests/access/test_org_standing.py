"""What a role in an organization grants inside its projects.

One role, held once. It means the same thing in every project it reaches, and which
projects that is comes from the scope — not from a second role assigned per project.
"""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.access.domain import ProjectRole
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.testing.factories import Factory


async def listed(client: AsyncClient, org_id: str) -> list[dict]:
    response = await client.get("/api/v2/projects", params={"org_id": org_id})
    return response.json()


async def test_an_owner_reaches_a_project_they_never_touched(client: AsyncClient, factory: Factory) -> None:
    """The case this exists for: someone creates a project, leaves the company, and
    the organization can still open it."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    employee = await factory.user("employee@example.com")
    await factory.org_member(organization, employee, OrgRole.DEVELOPER)

    agent = await factory.agent()
    project = await factory.project(employee, agent, org_id=organization.id)

    entries = await listed(client, str(organization.id))
    assert [entry["id"] for entry in entries] == [str(project.project_id)]
    assert entries[0]["role"] == str(ProjectRole.ADMIN)


async def test_a_developer_is_a_developer_everywhere_they_reach(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    developer = await factory.signed_in_user("dev@example.com")
    await factory.org_member(organization, developer, OrgRole.DEVELOPER)

    agent = await factory.agent()
    await factory.project(owner, agent, name="one", org_id=organization.id)
    await factory.project(owner, agent, name="two", org_id=organization.id)

    entries = await listed(client, str(organization.id))
    assert len(entries) == 2
    assert {entry["role"] for entry in entries} == {str(ProjectRole.DEVELOPER)}


async def test_a_scoped_member_reaches_only_the_projects_named(client: AsyncClient, factory: Factory) -> None:
    """The point of a scope. Everything else in the organization stays invisible."""
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    viewer = await factory.signed_in_user("viewer@example.com")
    await factory.org_member(organization, viewer, OrgRole.VIEWER)

    agent = await factory.agent()
    theirs = await factory.project(owner, agent, name="theirs", org_id=organization.id)
    await factory.project(owner, agent, name="hidden", org_id=organization.id)
    await factory.scoped_to(organization, viewer, theirs.project_id)

    entries = await listed(client, str(organization.id))
    assert [entry["id"] for entry in entries] == [str(theirs.project_id)]
    assert entries[0]["role"] == str(ProjectRole.VIEWER)


async def test_a_scope_does_not_narrow_an_admin(client: AsyncClient, factory: Factory) -> None:
    """Refused rather than quietly ignored: a screen that offers it has a bug, and a
    restriction an admin can lift in a click is not a restriction."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    admin = await factory.user("admin@example.com")
    await factory.org_member(organization, admin, OrgRole.ADMIN)

    agent = await factory.agent()
    project = await factory.project(owner, agent, org_id=organization.id)

    response = await client.put(
        f"/api/v2/orgs/{organization.id}/members/{admin.id}/projects",
        json={"scope": "selected", "project_ids": [str(project.project_id)]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "role_reaches_everything"


async def test_a_project_added_later_reaches_a_member_set_to_all(client: AsyncClient, factory: Factory) -> None:
    """`all` is a state, not every box ticked. Otherwise every new project would need
    someone to remember to go back and grant it."""
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    developer = await factory.signed_in_user("dev@example.com")
    await factory.org_member(organization, developer, OrgRole.DEVELOPER)

    agent = await factory.agent()
    later = await factory.project(owner, agent, name="later", org_id=organization.id)

    entries = await listed(client, str(organization.id))
    assert [entry["id"] for entry in entries] == [str(later.project_id)]


async def test_another_organization_reaches_nothing(client: AsyncClient, factory: Factory) -> None:
    theirs = await factory.user("theirs@example.com")
    their_org = await factory.org(theirs, name="theirs")
    stranger = await factory.signed_in_user("stranger@example.com")
    await factory.org(stranger, name="mine")

    agent = await factory.agent()
    await factory.project(theirs, agent, org_id=their_org.id)

    assert await listed(client, str(their_org.id)) == []
