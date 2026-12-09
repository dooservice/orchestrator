from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.ports import Ports
from dooservice_transport.protocol.messages import JobCompleted, JobFailed
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.ports import JobOutcomePort
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.modules.resources.models import UsageCurrentModel
from dooservice_orchestrator.modules.storage.service import BackupStorage
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport

from ..storage.conftest import build_storage

ENV = "6d1f3c2a-9b8e-4f7a-a1c2-3e4f5a6b7c8d"


async def setup(factory: Factory, locked: bool = False, fake_transport: FakeTransport | None = None):
    """A project with one production environment, `ENV`, which its server lists."""
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent(region="eu")
    if fake_transport is not None:
        fake_transport.replies["query.environments"] = {"environments": [{"id": ENV, "mode": "production"}]}
    return await factory.project(owner, agent, name="shop", locked=locked)


async def test_list_environments_proxies_agent(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    fake_transport.replies["query.environments"] = {"environments": [{"id": ENV, "mode": "production"}]}

    response = await client.get(f"/api/v2/projects/{project.project_id}/environments")
    assert response.status_code == 200
    assert response.json()["environments"][0]["id"] == ENV


async def test_provision_dispatches_development_env(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    fake_transport.replies["query.environments"] = {"environments": [{"id": ENV, "mode": "production"}]}

    response = await client.post(f"/api/v2/projects/{project.project_id}/environments", json={"neutralize": True})
    assert response.status_code == 202
    body = response.json()
    assert body["environment_id"]
    agent_id, kind, args = fake_transport.dispatches[-1]
    assert agent_id
    assert kind == "env.provision"
    assert args["mode"] == "development"
    assert args["neutralize"] is True
    assert args["branch"] is None


async def test_locked_project_blocks_rebuild_and_delete(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, locked=True, fake_transport=fake_transport)

    rebuild = await client.post(f"/api/v2/projects/{project.project_id}/environments/{ENV}/actions/rebuild")
    assert rebuild.status_code == 423

    delete = await client.delete(f"/api/v2/projects/{project.project_id}/environments/{ENV}")
    assert delete.status_code == 423


async def test_environment_operations_are_jobs(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Start, stop and delete answer at once with a job to follow, never holding the call open."""
    project = await setup(factory, fake_transport=fake_transport)
    fake_transport.replies["env.logs"] = {"logs": "log\n", "lines": 1}
    base = f"/api/v2/projects/{project.project_id}/environments/{ENV}"

    start = await client.post(f"{base}/actions/start")
    stop = await client.post(f"{base}/actions/stop")
    deleted = await client.delete(base)
    logs = await client.get(f"{base}/logs", params={"tail": 50})

    assert [start.status_code, stop.status_code, deleted.status_code] == [202, 202, 202]
    assert start.json()["job_id"]
    assert start.json()["nats_ws_url"]
    assert [(kind, args["environment_id"]) for _, kind, args in fake_transport.dispatches] == [
        ("env.start", ENV),
        ("env.stop", ENV),
        ("env.delete", ENV),
    ]
    assert fake_transport.dispatches[-1][2]["expired"] is False
    assert logs.json() == {"logs": "log\n", "lines": 1}
    assert fake_transport.requests[-1][2]["tail"] == 50


async def settle(app: FastAPI, agent: AgentModel, kind: str, environment_id: str, result: dict | None) -> None:
    """The agent's result for a job of `kind`, through the listener that reads them."""
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent.id, None, kind, environment_id)
    listener = ResultsListener(
        Ports.of(app).get(JobTransport),
        JobRepository(),
        AgentRepository(),
        outcomes=Ports.of(app).get(JobOutcomePort),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
    )
    if result is None:
        message = FakeMessage.of(f"results.{job_id}.{agent.agent_id}.failed", JobFailed(job_id=str(job_id), error="x"))
    else:
        message = FakeMessage.of(
            f"results.{job_id}.{agent.agent_id}.completed", JobCompleted(job_id=str(job_id), result=result)
        )
    await listener.on_message(message)
    assert message.acked


async def test_deleting_an_environment_forgets_its_reading_when_the_server_reports_it(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Its memory stops counting against the server once the job ends, not at a heartbeat that
    may never prune it."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    project = await factory.project(owner, agent, name="shop", org_id=organization.id)
    kept = await factory.usage(agent, project, organization, workers=1)
    gone = await factory.usage(agent, project, organization, workers=0, mode="development")

    deleted = await client.delete(f"/api/v2/projects/{project.project_id}/environments/{gone.environment_id}")
    assert deleted.status_code == 202
    assert await UsageCurrentModel.get_or_none(environment_id=gone.environment_id) is not None

    await settle(app, agent, "env.delete", str(gone.environment_id), {"deleted": True, "released_domains": []})

    assert await UsageCurrentModel.get_or_none(environment_id=gone.environment_id) is None
    assert await UsageCurrentModel.get_or_none(environment_id=kept.environment_id) is not None


async def test_list_is_served_from_what_is_kept_while_the_server_is_away(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The page opens with the server off: the last listing, moved by the jobs that ended since, marked stale."""
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent, name="shop")
    listed = {"id": ENV, "name": "shop", "mode": "production", "runtime_state": "running", "config": {}}
    fake_transport.replies["query.environments"] = {"environments": [listed]}
    url = f"/api/v2/projects/{project.project_id}/environments"

    live = (await client.get(url)).json()
    assert (live["stale"], live["agent_online"]) == (False, True)

    await settle(app, agent, "env.stop", ENV, {"environment_id": ENV, "runtime_state": "stopped"})
    await AgentModel.filter(id=agent.id).update(last_seen=datetime.now(UTC) - timedelta(hours=2))
    fake_transport.offline = True

    kept = await client.get(url)

    assert kept.status_code == 200
    body = kept.json()
    assert (body["stale"], body["agent_online"]) == (True, False)
    assert body["refreshed_at"]
    assert [(env["id"], env["name"], env["runtime_state"]) for env in body["environments"]] == [
        (ENV, "shop", "stopped")
    ]
    assert (await client.get(url, params={"live": "true"})).status_code == 502


async def test_tabs_say_unavailable_instead_of_failing(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    base = f"/api/v2/projects/{project.project_id}"
    await client.get(f"{base}/environments")
    fake_transport.offline = True

    backups = await client.get(f"{base}/backups", params={"environment_id": ENV})
    deployments = await client.get(f"{base}/deployments", params={"environment_id": ENV})

    assert (backups.status_code, backups.json()["items"], backups.json()["unavailable"]) == (200, [], True)
    assert (deployments.status_code, deployments.json()) == (200, {"deployments": [], "unavailable": True})


async def test_domains_and_backups_and_deployments(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await setup(factory, fake_transport=fake_transport)
    base = f"/api/v2/projects/{project.project_id}"
    fake_transport.replies["domain.set"] = {"ok": True}
    fake_transport.replies["domain.remove"] = {"ok": True}
    fake_transport.replies["domain.verify"] = {"verified": True}
    fake_transport.replies["query.backups"] = {"backups": []}
    fake_transport.replies["query.deployments"] = {"deployments": []}

    assert (
        await client.put(f"{base}/environments/{ENV}/domain", json={"domain": "shop.example.com"})
    ).status_code == 200
    assert (await client.post(f"{base}/environments/{ENV}/domain/verify")).status_code == 200
    assert (await client.delete(f"{base}/environments/{ENV}/domain")).status_code == 200

    assert (await client.get(f"{base}/backups", params={"environment_id": ENV})).status_code == 200
    created = await client.post(f"{base}/backups", json={"environment_id": ENV, "backup_type": "database"})
    assert created.status_code == 202
    assert fake_transport.dispatches[-1][1] == "backup.create"

    # Descarga y subida las firma el orchestrator: el agente ya no tiene credenciales.
    storage, _ = build_storage()
    Ports.of(app).replace(BackupStorage, storage)

    multipart = await client.post(
        f"{base}/backups/multipart-url",
        json={"environment_id": ENV, "file_size": 10, "environment_name": "shop"},
    )
    assert multipart.status_code == 200
    firmado = multipart.json()
    # The organization first: that is what keeps one customer's backups out of another's
    # reach without relying on project names being unique.
    assert firmado["object_key"].startswith(f"{project.org_id}/shop/shop/")

    completed = await client.post(
        f"{base}/backups/multipart-complete",
        json={
            "environment_id": ENV,
            "object_key": firmado["object_key"],
            "upload_id": firmado["upload_id"],
            "parts": [{"PartNumber": 1, "ETag": "abc"}],
            "file_size": 10,
            "backup_id": firmado["backup_id"],
            "destination": firmado["destination"],
        },
    )
    assert completed.status_code == 202

    download = await client.get(f"{base}/backups/{firmado['backup_id']}/download-url")
    assert download.json()["download_url"].endswith(firmado["object_key"])
    restored = await client.post(f"{base}/backups/b1/actions/restore", json={"environment_id": ENV, "origin": "vault"})
    assert restored.status_code == 202
    assert fake_transport.dispatches[-1][1] == "backup.restore"
    assert fake_transport.dispatches[-1][2]["origin"] == "vault"

    fake_transport.replies["query.backups"] = {"backups": [{"id": firmado["backup_id"]}]}
    listed = (await client.get(f"{base}/backups", params={"environment_id": ENV})).json()
    assert [copy["place"] for copy in listed["items"][0]["copies"]] == ["primary"]
    assert (listed["last_check"], listed["origins"]) == (None, False)

    deployments = await client.get(f"{base}/deployments", params={"environment_id": ENV})
    assert deployments.status_code == 200
    rollback = await client.post(f"{base}/deployments/actions/rollback", json={"environment_id": ENV, "revision": 3})
    assert rollback.status_code == 202
    assert fake_transport.dispatches[-1][1] == "env.rollback"


async def test_the_backups_a_server_lists_are_paged_newest_first(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The server answers with every backup; the panel gets them a page at a time, none twice, none lost,
    from agents that do not yet say why each is kept."""
    project = await setup(factory, fake_transport=fake_transport)
    same_moment = "2026-10-01T03:00:00+00:00"
    taken = [str(uuid.uuid4()) for _ in range(3)]
    fake_transport.replies["query.backups"] = {
        "backups": [
            {"id": taken[0], "created_at": "2026-09-30T03:00:00+00:00", "status": "completed", "steps": {}},
            {"id": taken[1], "created_at": same_moment, "status": "failed"},
            {"id": taken[2], "created_at": same_moment, "status": "completed"},
        ]
    }
    url = f"/api/v2/projects/{project.project_id}/backups"

    first = (await client.get(url, params={"environment_id": ENV, "limit": 2})).json()
    second = (await client.get(url, params={"environment_id": ENV, "limit": 2, "before": first["next_before"]})).json()

    assert [backup["id"] for backup in first["items"] + second["items"]] == sorted(taken[1:], reverse=True) + taken[:1]
    assert second["next_before"] is None
    assert first["items"][0]["kept_as"] == []
    assert first["items"][0]["on_server"] is None


async def test_viewer_cannot_operate(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent()
    project = await factory.project(owner, agent, org_id=organization.id)
    viewer = await factory.signed_in_user("viewer@example.com")
    await factory.org_member(organization, viewer, OrgRole.VIEWER)

    response = await client.post(f"/api/v2/projects/{project.project_id}/environments/{ENV}/actions/start")
    assert response.status_code == 403


async def test_another_projects_environment_cannot_be_reached_through_this_one(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """A member allowed on one project names another project's environment on the same
    server: the answer is the same as for an environment that does not exist."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    mine = await factory.project(owner, agent, name="shop", org_id=organization.id)
    theirs = await factory.project(owner, agent, name="blog", org_id=organization.id)
    reading = await factory.usage(agent, theirs, organization, workers=1)
    fake_transport.replies["env.stop"] = {"ok": True}

    stopped = await client.post(
        f"/api/v2/projects/{mine.project_id}/environments/{reading.environment_id}/actions/stop"
    )
    restored = await client.post(
        f"/api/v2/projects/{mine.project_id}/backups/b1/actions/restore",
        json={"environment_id": str(reading.environment_id)},
    )

    assert (stopped.status_code, stopped.json()["code"]) == (404, "environment_not_found")
    assert restored.status_code == 404
    assert "env.stop" not in [kind for _, kind, _ in fake_transport.requests + fake_transport.dispatches]
