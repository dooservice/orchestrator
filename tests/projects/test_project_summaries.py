"""What the list of projects shows of each one: its production and its last deployment."""

from __future__ import annotations

from dooservice_orchestrator.testing.factories import Factory

PRODUCTION = {
    "id": "6f1c1d1e-1111-4111-8111-111111111111",
    "mode": "production",
    "runtime_state": "running",
    "config": {"primary_domain": "shop.example.com"},
}
DEVELOPMENT = {"id": "6f1c1d1e-2222-4111-8111-111111111111", "mode": "development", "runtime_state": "running"}
DEPLOYMENT = {
    "id": "6f1c1d1e-3333-4111-8111-111111111111",
    "revision": 7,
    "status": "success",
    "commit_after": "abc1234",
    "commit_before": None,
}


async def test_each_project_brings_its_production_and_last_deployment(client, factory: Factory, fake_transport) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    project = await factory.project(owner, agent, org_id=organization.id)
    fake_transport.replies["query.environments"] = {"environments": [DEVELOPMENT, PRODUCTION]}
    fake_transport.replies["query.deployments"] = {"deployments": [DEPLOYMENT]}

    summaries = (await client.get("/api/v2/projects/summaries", params={"org_id": str(organization.id)})).json()

    [summary] = summaries
    assert summary["project_id"] == str(project.project_id)
    assert (summary["environment"]["id"], summary["environment"]["mode"]) == (PRODUCTION["id"], "production")
    assert summary["environment"]["config"]["primary_domain"] == "shop.example.com"
    assert (summary["deployment"]["revision"], summary["deployment"]["commit"]) == (7, None)


async def test_a_server_that_does_not_answer_leaves_the_project_without_them(
    client, factory: Factory, fake_transport
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    await factory.project(owner, agent, org_id=organization.id)
    fake_transport.offline = True

    summaries = (await client.get("/api/v2/projects/summaries", params={"org_id": str(organization.id)})).json()

    assert (summaries[0]["environment"], summaries[0]["deployment"]) == (None, None)
