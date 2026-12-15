"""A console on production: who opens it, and the backup it makes before it may write.

Owners and admins open it; a developer only once the organization trusts them with it,
and anybody else works on a copy instead. Every session makes a backup as it opens."""

from __future__ import annotations

from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.console.audit_models import ConsoleChangeGrantModel
from dooservice_orchestrator.modules.console.dependencies import ConsoleDependencies
from dooservice_orchestrator.modules.console.models import ConsoleSessionModel
from dooservice_orchestrator.modules.console.policy import ConsolePolicyModel
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.orgs.models import OrgMemberModel
from dooservice_orchestrator.testing.factories import Factory

from .test_console import CAPABLE, console_ready, console_url

PRODUCTION = {
    "id": "6f1c1d1e-1111-4111-8111-111111111111",
    "mode": "production",
    "runtime_state": "running",
    "odoo_version": "19.0",
}


async def ready(factory, fake_transport, *, ai: bool = False, capable: bool = True):
    owner, agent, project = await console_ready(factory, fake_transport)
    fake_transport.replies["query.environments"] = {"environments": [PRODUCTION]}
    fake_transport.replies["console.allow_changes"] = {"allowed": True}
    await ConsolePolicyModel.create(org_id=project.org_id, production_ai=ai)
    if capable:
        await AgentModel.filter(id=agent.id).update(announced_capabilities=f"{CAPABLE} console/production/1")
    return owner, agent, project


async def developer_on_production(client, factory: Factory, fake_transport, *, trusted: bool):
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    developer = await factory.user("dev@example.com")
    await factory.org_member(organization, developer, OrgRole.DEVELOPER)
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(announced_capabilities=f"{CAPABLE} console/production/1")
    project = await factory.project(owner, agent, org_id=organization.id)
    fake_transport.replies["query.environments"] = {"environments": [PRODUCTION]}
    fake_transport.replies["console.open"] = {"accepted": True}
    trust = {"scope": "all", "production_console": trusted}
    set_by_owner = await client.put(f"/api/v2/orgs/{organization.id}/members/{developer.id}/projects", json=trust)
    assert set_by_owner.json()["production_console"] is trusted
    await factory.sign_in(developer)
    return project


async def test_an_admin_opens_production_and_its_backup_starts(client, factory: Factory, fake_transport) -> None:
    _, _, project = await ready(factory, fake_transport)

    response = await client.post(console_url(project), json={})

    assert response.status_code == 201
    sent = next(args for _, kind, args in fake_transport.requests if kind == "console.open")
    assert (sent["production"], sent["production_ai"], sent["sealed_token"]) == (True, False, "")
    assert (await ConsoleChangeGrantModel.get()).state == "backing_up"
    assert "console.allow_changes" not in [kind for _, kind, _ in fake_transport.requests]


async def test_a_developer_opens_production_only_when_trusted(client, factory: Factory, fake_transport) -> None:
    project = await developer_on_production(client, factory, fake_transport, trusted=False)

    refused = await client.post(console_url(project), json={})

    assert refused.json()["code"] == "console_production_not_allowed"
    assert "console.open" not in [kind for _, kind, _ in fake_transport.requests]


async def test_a_trusted_developer_opens_production(client, factory: Factory, fake_transport) -> None:
    project = await developer_on_production(client, factory, fake_transport, trusted=True)

    response = await client.post(console_url(project), json={})
    listed = (await client.get("/api/v2/projects", params={"org_id": str(project.org_id)})).json()

    assert response.status_code == 201
    assert "environment:console:production" in listed[0]["permissions"]


async def test_the_ai_on_production_needs_its_own_switch(client, factory: Factory, fake_transport) -> None:
    _, _, project = await ready(factory, fake_transport, ai=False)

    response = await client.post(console_url(project), json={"tool": "claude"})

    assert response.json()["code"] == "console_production_ai_off"


async def test_an_older_agent_is_not_asked(client, factory: Factory, fake_transport) -> None:
    _, _, project = await ready(factory, fake_transport, capable=False)

    response = await client.post(console_url(project), json={})

    assert response.json()["code"] == "console_production_unsupported"
    assert "console.open" not in [kind for _, kind, _ in fake_transport.requests]


async def test_it_writes_once_the_backup_is_done_until_it_ends(app, client, factory: Factory, fake_transport) -> None:
    _, _, project = await ready(factory, fake_transport)
    opened = (await client.post(console_url(project), json={})).json()
    backups = ConsoleDependencies.build_console_backup(Ports.of(app))

    await JobModel.filter(id=(await ConsoleChangeGrantModel.get()).backup_job_id).update(status="completed")
    await backups.sweep()
    shown = (await client.get(f"{console_url(project)}/{opened['session_id']}/backup")).json()
    assert shown["state"] == "active"
    assert shown["ready_at"] is not None
    assert fake_transport.requests[-1][2]["until"] > 0

    await ConsoleSessionModel.filter(id=opened["session_id"]).update(ended_at="2026-10-13T00:00:00+00:00")
    await backups.sweep()
    assert (await ConsoleChangeGrantModel.get()).state == "ended"
    assert fake_transport.requests[-1][2]["until"] == 0


async def test_a_failed_backup_allows_nothing(app, client, factory: Factory, fake_transport) -> None:
    _, _, project = await ready(factory, fake_transport)
    await client.post(console_url(project), json={})

    await JobModel.filter(id=(await ConsoleChangeGrantModel.get()).backup_job_id).update(status="failed")
    await ConsoleDependencies.build_console_backup(Ports.of(app)).sweep()

    assert (await ConsoleChangeGrantModel.get()).state == "failed"
    assert "console.allow_changes" not in [kind for _, kind, _ in fake_transport.requests]


async def test_a_developer_no_longer_trusted_loses_production_at_the_next_renewal(
    client, factory: Factory, fake_transport
) -> None:
    """Renewing goes through the production gate again: trust taken away ends the shell."""
    project = await developer_on_production(client, factory, fake_transport, trusted=True)
    opened = (await client.post(console_url(project), json={})).json()["session_id"]
    await OrgMemberModel.filter(production_console=True).update(production_console=False)

    refused = await client.post(f"{console_url(project)}/{opened}/credentials")

    assert refused.json()["code"] == "console_production_not_allowed"
    assert (await ConsoleSessionModel.get(id=opened)).ended_at is not None
