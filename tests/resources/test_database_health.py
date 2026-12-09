"""What is making an environment's Odoo database big.

The orchestrator's share of this is small on purpose: it asks the machine and passes
the answer on. What is worth pinning is that it asks the right machine, that only
somebody who can see the project can ask, and that a server which cannot answer
produces a report rather than a broken page.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_orchestrator.modules.resources.models import UsageCurrentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def reported(project, agent) -> uuid.UUID:
    """An environment of the project, as its server reported it."""
    environment = uuid.uuid4()
    await UsageCurrentModel.create(
        environment_id=environment,
        org_id=project.org_id,
        agent_id=agent.id,
        project_id=project.project_id,
        workers=1,
        mode="production",
        runtime_state="running",
        received_at=datetime.now(UTC),
    )
    return environment


async def test_the_report_comes_from_the_agent_hosting_the_project(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    environment = await reported(project, agent)
    fake_transport.replies["query.db_health"] = {
        "database": "shop",
        "reachable": True,
        "total_bytes": 2_660_000_000,
        "tables": [{"name": "mail_message", "bytes": 2_372_000_000, "rows": 3_700_000}],
        "findings": [{"code": "mail_message", "table": "mail_message", "count": 3_700_000}],
    }

    response = await client.get(
        f"/api/v2/resources/projects/{project.project_id}/environments/{environment}/database-health"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["tables"][0]["name"] == "mail_message"
    assert body["findings"][0]["count"] == 3_700_000


async def test_a_database_that_could_not_be_read_is_still_a_report(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Somebody opened this out of curiosity. It should say the database could not be
    read and leave the rest of the page working."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    fake_transport.replies["query.db_health"] = {
        "database": "shop",
        "reachable": False,
        "total_bytes": 2_660_000_000,
        "error": 'FATAL: database "shop" does not exist',
    }

    response = await client.get(
        f"/api/v2/resources/projects/{project.project_id}/environments/{await reported(project, agent)}/database-health"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reachable"] is False
    assert body["total_bytes"] == 2_660_000_000
    assert "FATAL" in body["error"]


async def test_somebody_outside_the_project_cannot_ask(client, factory: Factory, fake_transport: FakeTransport) -> None:
    """A table list is a description of a customer's business — how many messages,
    how many partners, which modules are installed."""
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(owner, agent, name="shop", org_id=organization.id)
    await factory.signed_in_user("stranger@example.com")

    response = await client.get(
        f"/api/v2/resources/projects/{project.project_id}/environments/{await reported(project, agent)}/database-health"
    )

    assert response.status_code in (403, 404)


async def test_another_projects_environment_is_not_found(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    mine = await factory.project(user, agent, name="shop", org_id=organization.id)
    other = await factory.project(user, agent, name="crm", org_id=organization.id)

    response = await client.get(
        f"/api/v2/resources/projects/{mine.project_id}/environments/{await reported(other, agent)}/database-health"
    )

    assert response.status_code == 404
