"""Passwords in an environment's configuration never reach a browser."""

from __future__ import annotations

from dooservice_orchestrator.testing.factories import Factory

SECRET = {
    "id": "6f1c1d1e-1111-4111-8111-111111111111",
    "name": "acme",
    "mode": "production",
    "runtime_state": "running",
    "container_id": "c0ffee",
    "config": {"pg_db_name": "db", "pg_db_password": "x", "admin_password": "y", "primary_domain": "acme.example"},
}


async def test_the_environment_list_has_no_passwords(client, factory: Factory, fake_transport) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    fake_transport.replies["query.environments"] = {"environments": [SECRET]}

    response = await client.get(f"/api/v2/projects/{project.project_id}/environments")

    [environment] = response.json()["environments"]
    assert (environment["mode"], environment["runtime_state"]) == ("production", "running")
    assert environment["config"]["primary_domain"] == "acme.example"
    assert '"x"' not in response.text
    assert '"y"' not in response.text
    assert "c0ffee" not in response.text


async def test_the_project_summaries_have_no_passwords(client, factory: Factory, fake_transport) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    await factory.project(owner, agent, org_id=organization.id)
    fake_transport.replies["query.environments"] = {"environments": [SECRET]}
    fake_transport.replies["query.deployments"] = {"deployments": []}

    response = await client.get("/api/v2/projects/summaries", params={"org_id": str(organization.id)})

    assert response.json()[0]["environment"]["config"]["primary_domain"] == "acme.example"
    assert "pg_db_password" not in response.text
    assert "admin_password" not in response.text
