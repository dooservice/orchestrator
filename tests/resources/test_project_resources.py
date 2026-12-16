"""What a project runs, and changing it.

One number is configurable — the production workers — and two things bound it: it
never goes down while sessions are being served on it, and it never goes past what the
machine has. Everything else on this screen is measured, not chosen.
"""

from __future__ import annotations

from datetime import UTC, datetime

from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.resources.models import ProjectResourcesModel
from dooservice_orchestrator.modules.resources.worker_changes import WorkerChanges
from dooservice_orchestrator.testing.factories import Factory


async def test_a_project_reports_its_size_beside_its_server(client, factory: Factory) -> None:
    """Both figures on one response, because the question the screen exists to answer
    is not "how big am I" but "can I be bigger"."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="geo-1", mem_total_gb=16, mem_used_gb=4, disk_total_gb=200, disk_used_gb=20
    )
    project = await factory.project(user, agent, name="shop", org_id=organization.id, production_workers=2)

    response = await client.get(f"/api/v2/resources/projects/{project.project_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["production_workers"] == 2
    assert body["memory_gb"] == 1.4375
    assert body["capacity"]["agent_name"] == "geo-1"
    assert body["capacity"]["memory_free_gb"] == 12


async def test_the_rungs_carry_their_cost_and_whether_they_fit(client, factory: Factory) -> None:
    """A button that fails on press is worse than one drawn disabled: the customer
    finds the ceiling either way, but only one of them tells them where it is."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", mem_total_gb=4, mem_used_gb=3, disk_total_gb=200, disk_used_gb=20)
    project = await factory.project(user, agent, name="shop", org_id=organization.id, production_workers=1)

    response = await client.get(f"/api/v2/resources/projects/{project.project_id}")

    tiers = {tier["workers"]: tier for tier in response.json()["tiers"]}
    assert (tiers[2]["memory_gb"], tiers[2]["ceiling_gb"]) == (1.4375, 3.0)
    assert tiers[2]["fits"], "1 GB free covers the 0.3125 GB more that two workers are guaranteed"
    assert not tiers[8]["fits"], "2.2 GB more on a machine with 1 GB free"


async def test_growing_deploys_and_is_remembered(client, factory: Factory, fake_transport) -> None:
    """The row and the machine move together. Recording four workers without telling
    the agent leaves a screen that says four beside an instance running one."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", mem_total_gb=32, mem_used_gb=4, disk_total_gb=200, disk_used_gb=20)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    fake_transport.replies["query.environments"] = {
        "environments": [{"id": str(project.project_id), "mode": "production"}]
    }

    response = await client.put(
        f"/api/v2/resources/projects/{project.project_id}/workers", json={"production_workers": 4}
    )

    assert response.status_code == 200
    assert response.json()["production_workers"] == 4
    assert (await ProjectResourcesModel.get(project_id=project.project_id)).production_workers == 4
    assert any(kind == "env.update_workers" for _, kind, _ in fake_transport.dispatches)


async def test_more_than_the_machine_holds_is_refused_with_the_numbers(client, factory: Factory) -> None:
    """409 rather than 402: nothing is wrong with the request or with who made it, and
    the answer is a smaller instance or a bigger server."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", mem_total_gb=4, mem_used_gb=3.5, disk_total_gb=200, disk_used_gb=20)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)

    response = await client.put(
        f"/api/v2/resources/projects/{project.project_id}/workers", json={"production_workers": 8}
    )

    assert response.status_code == 409
    assert response.json()["code"] == "insufficient_capacity"


async def test_workers_do_not_shrink(client, factory: Factory) -> None:
    """Dropping workers strands the sessions they are serving. Growing is a restart
    somebody chose; shrinking is one their customers notice."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", mem_total_gb=32, mem_used_gb=4, disk_total_gb=200, disk_used_gb=20)
    project = await factory.project(user, agent, name="shop", org_id=organization.id, production_workers=4)

    response = await client.put(
        f"/api/v2/resources/projects/{project.project_id}/workers", json={"production_workers": 2}
    )

    assert response.status_code == 409
    assert response.json()["code"] == "workers_cannot_decrease"


async def test_fewer_workers_wait_for_the_maintenance_window(app, client, factory: Factory, fake_transport) -> None:
    """Nobody is working then, so a restart cuts nobody off; outside it nothing is sent."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", mem_total_gb=32, mem_used_gb=4, disk_total_gb=200, disk_used_gb=20)
    project = await factory.project(user, agent, name="shop", org_id=organization.id, production_workers=4)
    fake_transport.replies["query.environments"] = {
        "environments": [{"id": str(project.project_id), "mode": "production"}]
    }
    hour = datetime.now(UTC).hour
    await AgentModel.filter(id=agent.id).update(maintenance_start=(hour + 1) % 24, maintenance_end=(hour + 2) % 24)

    response = await client.put(
        f"/api/v2/resources/projects/{project.project_id}/workers",
        json={"production_workers": 2, "when": "maintenance"},
    )
    assert response.json()["pending_workers"] == 2
    assert await WorkerChanges(Ports.of(app)).run() == 0

    await AgentModel.filter(id=agent.id).update(maintenance_start=hour, maintenance_end=(hour + 1) % 24)
    assert await WorkerChanges(Ports.of(app)).run() == 1

    resources = await ProjectResourcesModel.get(project_id=project.project_id)
    assert (resources.production_workers, resources.pending_workers) == (2, None)
    assert any(kind == "env.update_workers" for _, kind, _ in fake_transport.dispatches)
