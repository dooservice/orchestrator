"""A clone is made from the environment as it is, or from one of its backups when its
server can; a server that cannot is told so before anything is dispatched."""

from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from .test_environments import ENV, setup

BACKUP_ID = "0c5e0f6a-3c1b-4f53-9d7e-1b2a3c4d5e6f"


async def clone(client: AsyncClient, project_id: str, **body: object):
    return await client.post(f"/api/v2/projects/{project_id}/environments/{ENV}/actions/clone", json=body)


async def test_a_clone_from_a_backup_takes_that_backup_and_where_its_file_comes_from(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    await AgentModel.filter(id=project.agent_id).update(announced_capabilities="clone/from-backup")

    response = await clone(client, str(project.project_id), new_branch=False, backup_id=BACKUP_ID, origin="vault")

    assert response.status_code == 202
    _, kind, args = fake_transport.dispatches[-1]
    assert kind == "env.clone"
    assert (args["source_environment_id"], args["backup_id"], args["origin"]) == (ENV, BACKUP_ID, "vault")


async def test_a_clone_without_a_backup_is_of_the_environment_as_it_is(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)

    response = await clone(client, str(project.project_id), new_branch=False)

    assert response.status_code == 202
    assert fake_transport.dispatches[-1][2]["backup_id"] == ""


async def test_a_server_that_cannot_clone_a_backup_is_told_before_anything(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    before = len(fake_transport.dispatches)

    response = await clone(client, str(project.project_id), new_branch=False, backup_id=BACKUP_ID)

    assert response.status_code == 409
    assert response.json()["code"] == "clone_from_backup_unsupported"
    assert len(fake_transport.dispatches) == before
