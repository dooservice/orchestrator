from __future__ import annotations

import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.addons.models import RepoKeyModel, SubmoduleModel
from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.projects.models import ProjectAgentModel
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.modules.resources.models import ProjectResourcesModel, UsageCurrentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def test_name_availability(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent()
    await factory.project(owner, agent, name="taken")
    scope = {"org_id": str(organization.id)}

    taken = await client.get("/api/v2/projects/name-availability", params={"name": "taken", **scope})
    assert taken.json() == {"available": False}
    free = await client.get("/api/v2/projects/name-availability", params={"name": "free", **scope})
    assert free.json() == {"available": True}


async def test_create_project_full_flow(client: AsyncClient, factory: Factory, fake_transport: FakeTransport) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project_id = uuid.uuid4()
    fake_transport.replies["project.create"] = {"project_id": str(project_id), "public_key": "ssh-ed25519 KEY"}

    response = await client.post(
        "/api/v2/projects",
        json={
            "name": "shop",
            "odoo_version": "19.0",
            "agent_pk": str(agent.id),
            "admin_email": "a@b.c",
            "admin_password": "a-long-password",
            "production_workers": 2,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["project_id"] == str(project_id)
    assert body["public_key"] == "ssh-ed25519 KEY"
    assert body["nats_ws_url"] == "ws://fake:9222"

    mapping = await ProjectAgentModel.get(project_id=project_id)
    assert mapping.project_name == "shop"
    assert mapping.org_id == organization.id

    assert len(fake_transport.dispatches) == 1
    agent_id, kind, args = fake_transport.dispatches[0]
    assert agent_id
    assert kind == "env.provision"
    assert args["mode"] == "production"
    assert args["neutralize"] is False
    assert args["base_workers"] == 2
    assert await JobModel.filter(kind="env.provision").count() == 1

    listed = await client.get("/api/v2/projects", params={"org_id": str(organization.id)})
    assert listed.status_code == 200
    entry = listed.json()[0]
    assert entry["name"] == "shop"
    assert entry["role"] == "admin"
    assert "project:delete" in entry["permissions"]


async def test_a_project_is_not_created_on_a_server_without_room(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Its production instance has to fit in memory to start at all. Refused before the
    server is asked for anything, so nothing is left half created."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(
        region="eu",
        owner_org_id=organization.id,
        mem_total_gb=3.73,
        mem_used_gb=1.2,
        disk_total_gb=40,
        disk_used_gb=10,
    )
    fake_transport.replies["project.create"] = {"project_id": str(uuid.uuid4()), "public_key": "ssh-ed25519 KEY"}
    request = {
        "agent_pk": str(agent.id),
        "admin_email": "a@b.c",
        "admin_password": "a-long-password",
        "production_workers": 1,
    }

    first = await client.post("/api/v2/projects", json={"odoo_version": "19.0", "name": "shop", **request})
    second = await client.post("/api/v2/projects", json={"odoo_version": "19.0", "name": "blog", **request})

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["code"] == "insufficient_capacity"
    assert [kind for _, kind, _ in fake_transport.requests].count("project.create") == 1


async def test_create_project_on_a_server_that_does_not_exist(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("owner@example.com")
    body = {"odoo_version": "19.0", "name": "shop", "agent_pk": str(uuid.uuid4()), "admin_password": "a-long-password"}
    response = await client.post("/api/v2/projects", json=body)
    assert response.status_code == 404
    assert response.json()["code"] == "agent_not_found"


async def test_lock_blocks_delete(client: AsyncClient, factory: Factory, fake_transport: FakeTransport) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent, name="prod")

    locked = await client.put(f"/api/v2/projects/{project.project_id}/lock")
    assert locked.json() == {"locked": True}

    blocked = await client.delete(f"/api/v2/projects/{project.project_id}")
    assert blocked.status_code == 423
    assert blocked.json()["code"] == "project_locked"

    unlocked = await client.delete(f"/api/v2/projects/{project.project_id}/lock")
    assert unlocked.json() == {"locked": False}

    deleted = await client.delete(f"/api/v2/projects/{project.project_id}")
    assert deleted.status_code == 200
    assert await ProjectAgentModel.get_or_none(project_id=project.project_id) is None
    # Sent, not awaited: a server that does not answer cannot stop a project being deleted
    # nor leave the deletion half done.
    assert fake_transport.dispatches[-1][1] == "project.delete"


async def test_deleting_a_servers_last_project_frees_its_memory(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """A server left with no environments reports an empty list, which the heartbeat
    never prunes from: the readings have to go when the project does, or they keep
    holding its memory against every project asked for afterwards."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(
        region="eu",
        owner_org_id=organization.id,
        mem_total_gb=3.73,
        mem_used_gb=0.5,
        disk_total_gb=40,
        disk_used_gb=10,
    )
    project = await factory.project(owner, agent, name="demo", org_id=organization.id)
    await factory.usage(agent, project, organization, workers=1)
    await factory.usage(agent, project, organization, workers=0, mode="development")
    fake_transport.replies["project.delete"] = {"ok": True}

    deleted = await client.delete(f"/api/v2/projects/{project.project_id}")

    assert deleted.status_code == 200
    assert await UsageCurrentModel.filter(project_id=project.project_id).count() == 0
    assert (await AgentCapacity().of(agent.id)).memory_committed_gb == 0.9325, "only what PostgreSQL holds is left"


async def test_agent_hosting_projects_cannot_be_deleted(client: AsyncClient, factory: Factory) -> None:
    """Authorization is not the last word: even the owner who is allowed to remove
    their server is refused while projects still point at it. The foreign key is what
    actually says no, so a permission bug cannot turn into data loss."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(region="eu", ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await factory.project(owner, agent)

    blocked_delete = await client.delete(f"/api/v2/agents/{agent.id}")
    assert blocked_delete.status_code == 409
    assert blocked_delete.json()["code"] == "agent_has_projects"


async def test_a_pool_machine_is_not_visible_to_the_project_running_on_it(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(region="eu")
    await factory.project(owner, agent)

    agents = await client.get("/api/v2/agents", params={"org_id": str(organization.id)})
    assert agents.status_code == 200
    assert agents.json() == []


async def test_dedicated_agent_delete_needs_every_project_to_agree(client: AsyncClient, factory: Factory) -> None:
    """The owning organization's admin still cannot pull the server out from under a
    project they are not an admin of."""
    owner = await factory.user("owner@example.com")
    admin = await factory.signed_in_user("admin@example.com")
    organization = await factory.org(admin)
    agent = await factory.agent(region="eu", ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await factory.project(owner, agent)

    response = await client.delete(f"/api/v2/agents/{agent.id}")
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


async def test_there_is_no_route_that_sends_any_job(client: AsyncClient, factory: Factory) -> None:
    """Every job starts from a route that checks who may do it; the generic one is gone."""
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)

    sent = await client.post(
        "/api/v2/jobs", json={"kind": "project.delete", "payload": {}, "project_id": str(project.project_id)}
    )

    assert sent.status_code in (404, 405)


async def test_a_job_is_read_only_by_its_organization(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent.id, None, "env.rebuild", "e1")

    mine = await client.get(f"/api/v2/jobs/{job_id}")
    await factory.signed_in_user("outsider@example.com")
    theirs = await client.get(f"/api/v2/jobs/{job_id}")

    assert mine.status_code == 200
    assert theirs.status_code == 404


async def test_deleting_a_project_leaves_nothing_of_it_behind(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Each module knows which rows are its own and none knows the others'. Deleting them
    from one service meant remembering them all, and it did not: resources and usage of
    projects deleted days before were left behind, and the tables added later inherited
    the same oversight.
    """
    owner = await factory.signed_in_user("leftovers@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    await SubmoduleModel.create(
        project_id=project.project_id, environment_id="env-1", repo_url="https://github.com/acme/x", path="acme/x"
    )
    await RepoKeyModel.create(project_id=project.project_id, repo_url="https://github.com/acme/x")
    deleted = await client.delete(f"/api/v2/projects/{project.project_id}")

    assert deleted.status_code == 200, deleted.text
    for model in (RepoKeyModel, SubmoduleModel, ProjectResourcesModel, UsageCurrentModel):
        assert await model.filter(project_id=project.project_id).count() == 0, model.__name__


async def test_a_name_that_is_not_a_dns_label_or_is_reserved_is_refused(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Production answers on `<name>.<platform domain>` and the agent uses the name as a
    folder, so a path, a dot, markup or a name the platform keeps never reaches it."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    request = {"agent_pk": str(agent.id), "admin_email": "a@b.c", "admin_password": "a-long-password"}

    malformed = [
        await client.post("/api/v2/projects", json={"odoo_version": "19.0", "name": name, **request})
        for name in ("..", "a.b", "API", "<img src=x>", "x" * 41, "ab")
    ]
    reserved = [
        await client.post("/api/v2/projects", json={"odoo_version": "19.0", "name": name, **request})
        for name in ("app", "api", "get", "shop-development-ab12")
    ]

    assert {answer.status_code for answer in malformed} == {422}
    assert {answer.status_code for answer in reserved} == {422}
    assert {answer.json()["fields"][0]["code"] for answer in reserved} == {"reserved_name"}
    assert "project.create" not in [kind for _, kind, _ in fake_transport.requests]


async def test_a_viewer_cannot_create_projects(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    viewer = await factory.signed_in_user("viewer@example.com")
    await factory.org_member(organization, viewer)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)

    refused = await client.post(
        "/api/v2/projects",
        json={
            "name": "shop",
            "odoo_version": "19.0",
            "agent_pk": str(agent.id),
            "org_id": str(organization.id),
            "admin_email": "a@b.c",
            "admin_password": "a-long-password",
        },
    )

    assert refused.status_code == 403
