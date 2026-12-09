"""A server's public status page: only its admins turn it on, anybody with the link reads
it, and it says what was down and for how long without naming anything behind it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.alerts.models import AlertModel
from dooservice_orchestrator.testing.factories import Factory


async def dedicated_server(factory: Factory):
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(
        ownership="dedicated",
        owner_org_id=organization.id,
        registered_at=datetime.now(UTC) - timedelta(days=200),
    )
    return agent


async def event(agent_pk: uuid.UUID, kind: str, state: str, at: datetime, detail: str = "") -> None:
    await AlertModel.create(
        id=uuid.uuid4().hex,
        state=state,
        subject_id=agent_pk,
        agent_id=agent_pk,
        kind=kind,
        subject="shop production",
        detail=detail,
        occurred_at=at,
    )


async def test_its_admins_turn_it_on_and_anybody_reads_it(client: AsyncClient, factory: Factory) -> None:
    agent = await dedicated_server(factory)
    now = datetime.now(UTC)
    await event(agent.id, "agent_offline", "opened", now - timedelta(hours=3), json.dumps({"minutes": 5}))
    await event(agent.id, "agent_offline", "resolved", now - timedelta(hours=2, minutes=55))

    page = (await client.put(f"/api/v2/agents/{agent.id}/status-page", json={"title": "Acme ERP"})).json()
    report = await client.get(f"/api/v2/public/status/{page['slug']}")

    assert report.status_code == 200, report.text
    body = report.json()
    assert (body["title"], body["level"]) == ("Acme ERP", "operational")
    server = next(component for component in body["components"] if component["key"] == "server")
    assert len(server["days"]) == 90
    assert server["uptime_percent"] < 100
    assert body["incidents"][0]["title"] == "Server not responding"
    assert body["incidents"][0]["minutes"] == 10
    assert "shop" not in report.text
    assert agent.agent_id not in report.text


async def test_an_open_outage_is_shown_as_now(client: AsyncClient, factory: Factory) -> None:
    agent = await dedicated_server(factory)
    await event(agent.id, "environment_down", "opened", datetime.now(UTC) - timedelta(minutes=20))
    page = (await client.put(f"/api/v2/agents/{agent.id}/status-page", json={})).json()

    body = (await client.get(f"/api/v2/public/status/{page['slug']}")).json()

    assert body["level"] == "partial_outage"
    assert body["incidents"][0]["ended_at"] is None


async def test_a_rotated_link_stops_working(client: AsyncClient, factory: Factory) -> None:
    agent = await dedicated_server(factory)
    old = (await client.put(f"/api/v2/agents/{agent.id}/status-page", json={})).json()["slug"]

    new = (await client.post(f"/api/v2/agents/{agent.id}/status-page/rotate")).json()["slug"]

    assert new != old
    assert (await client.get(f"/api/v2/public/status/{old}")).status_code == 404
    assert (await client.get(f"/api/v2/public/status/{new}")).status_code == 200


async def test_turned_off_it_is_gone(client: AsyncClient, factory: Factory) -> None:
    agent = await dedicated_server(factory)
    slug = (await client.put(f"/api/v2/agents/{agent.id}/status-page", json={})).json()["slug"]

    assert (await client.delete(f"/api/v2/agents/{agent.id}/status-page")).status_code == 204

    assert (await client.get(f"/api/v2/public/status/{slug}")).status_code == 404
    assert (await client.get(f"/api/v2/agents/{agent.id}/status-page")).json()["enabled"] is False


async def test_somebody_else_cannot_turn_it_on(client: AsyncClient, factory: Factory) -> None:
    agent = await dedicated_server(factory)
    await factory.signed_in_user("stranger@example.com")

    response = await client.put(f"/api/v2/agents/{agent.id}/status-page", json={})

    assert response.status_code in (403, 404)
