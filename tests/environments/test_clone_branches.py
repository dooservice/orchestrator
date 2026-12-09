"""A clone chooses its branch as a new environment does: the repository's default, one
that already exists, or a new one forked from the branch asked for."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.github.models import ProjectGitHubModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from .test_clone_from_backup import clone
from .test_environments import ENV


async def linked(factory: Factory, fake_transport: FakeTransport):
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent(region="eu")
    fake_transport.replies["query.environments"] = {"environments": [{"id": ENV, "mode": "production"}]}
    project = await factory.project(owner, agent, name="shop", repo_full_name="acme/shop")
    await ProjectGitHubModel.create(
        project_id=project.project_id,
        owner_user_id=owner.id,
        repo_full_name="acme/shop",
        repo_id=42,
        default_branch="main",
        env_branch_map={ENV: "release"},
    )
    return project


async def test_a_clone_on_the_default_branch_takes_the_repository_default(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await linked(factory, fake_transport)

    response = await clone(client, str(project.project_id), new_branch=False)

    assert response.status_code == 202
    assert fake_transport.dispatches[-1][2]["branch"] == "main"


async def test_a_clone_on_an_existing_branch_takes_that_branch(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await linked(factory, fake_transport)

    response = await clone(client, str(project.project_id), new_branch=False, branch="feature-x")

    assert response.status_code == 202
    assert fake_transport.dispatches[-1][2]["branch"] == "feature-x"
    link = await ProjectGitHubModel.get(project_id=project.project_id)
    assert response.json()["environment_id"] in link.env_branch_map
    assert "feature-x" in link.env_branch_map.values()


async def test_a_clone_on_a_new_branch_names_it(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await linked(factory, fake_transport)

    response = await clone(client, str(project.project_id), new_branch=True, branch="dev-ana", source_branch="main")

    assert response.status_code == 202
    assert fake_transport.dispatches[-1][2]["branch"] == "dev-ana"
