"""Opening a terminal on an environment from the dashboard.

A shell inside an environment's container is everything its Odoo can do and more, so
most of what is pinned here is who is turned away and why — before the agent is asked,
and with a record left either way.
"""

from __future__ import annotations

from dooservice_transport.credentials import CredentialsFile
from dooservice_transport.errors import AgentError
from dooservice_transport.protocol.messages import AgentHeartbeat
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.console.listener import ConsoleEventListener
from dooservice_orchestrator.modules.console.models import ConsoleSessionModel
from dooservice_orchestrator.modules.console.repository import ConsoleSessionRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeTransport, FakeUsage
from dooservice_protocol import ConsoleEvent, ConsoleEventType

RUNNING_DEVELOPMENT = {
    "id": "6f1c1d1e-1111-4111-8111-111111111111",
    "mode": "development",
    "runtime_state": "running",
    "odoo_version": "19.0",
    "has_repository": True,
}
OPERATOR_READY = RUNNING_DEVELOPMENT
CAPABLE = "console/1 operator/19.0"


async def console_ready(factory: Factory, fake_transport: FakeTransport, locked: bool = False, capable: bool = True):
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    if capable:
        await AgentModel.filter(id=agent.id).update(announced_capabilities=CAPABLE)
    project = await factory.project(owner, agent, locked=locked)
    fake_transport.replies["query.environments"] = {"environments": [RUNNING_DEVELOPMENT]}
    fake_transport.replies["console.open"] = {"accepted": True}
    fake_transport.replies["console.close"] = {"closed": True}
    return owner, agent, project


def console_url(project, environment: str = "6f1c1d1e-1111-4111-8111-111111111111") -> str:
    return f"/api/v2/projects/{project.project_id}/environments/{environment}/console"


async def test_an_admin_gets_a_terminal_on_a_running_environment(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner, agent, project = await console_ready(factory, fake_transport)

    response = await client.post(console_url(project), json={"cols": 120, "rows": 40})

    assert response.status_code == 201
    body = response.json()
    assert body["agent_id"] == agent.agent_id
    agent_id, kind, args = fake_transport.requests[-1]
    assert (agent_id, kind) == (agent.agent_id, "console.open")
    assert args == {
        "session_id": body["session_id"],
        "environment_id": "6f1c1d1e-1111-4111-8111-111111111111",
        "tool": "shell",
        "cols": 120,
        "rows": 40,
        "language": "",
        "author_name": owner.display_name or owner.email,
        "author_email": owner.email,
        "sealed_token": "",
        "user_id": str(owner.id),
        "resume": True,
        "production": False,
        "production_ai": False,
    }
    session = await ConsoleSessionModel.get(id=body["session_id"])
    assert session.user_id == owner.id
    assert session.ended_at is None


async def test_the_credentials_reach_that_session_and_no_other(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, agent, project = await console_ready(factory, fake_transport)

    body = (await client.post(console_url(project), json={})).json()

    publish, subscribe = CredentialsFile.grants(CredentialsFile.read_jwt(body["nats_creds"]) or "")
    session = body["session_id"]
    assert publish == {f"console.{agent.agent_id}.{session}.in", f"console.{agent.agent_id}.{session}.ctl"}
    assert subscribe == {f"console.{agent.agent_id}.{session}.out", f"console.{agent.agent_id}.{session}.evt"}


async def a_member_tries(factory: Factory, fake_transport: FakeTransport, role: OrgRole):
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(announced_capabilities=CAPABLE)
    project = await factory.project(owner, agent, org_id=organization.id)
    member = await factory.signed_in_user("member@example.com")
    await factory.org_member(organization, member, role)
    fake_transport.replies["query.environments"] = {"environments": [RUNNING_DEVELOPMENT]}
    fake_transport.replies["console.open"] = {"accepted": True}
    return project


async def test_a_developer_gets_a_console_on_development(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    project = await a_member_tries(factory, fake_transport, OrgRole.DEVELOPER)

    response = await client.post(console_url(project), json={})

    assert response.status_code == 201


async def test_a_viewer_is_turned_away(client: AsyncClient, factory: Factory, fake_transport: FakeTransport) -> None:
    project = await a_member_tries(factory, fake_transport, OrgRole.VIEWER)

    response = await client.post(console_url(project), json={})

    assert response.status_code == 403
    assert fake_transport.requests == []


async def test_a_locked_project_takes_no_console(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport, locked=True)

    assert (await client.post(console_url(project), json={})).status_code == 423


async def test_a_stopped_environment_takes_no_console(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    fake_transport.replies["query.environments"] = {
        "environments": [
            {"id": "6f1c1d1e-1111-4111-8111-111111111111", "mode": "development", "runtime_state": "stopped"}
        ],
    }

    response = await client.post(console_url(project), json={})

    assert response.status_code == 409
    assert response.json()["code"] == "console_environment_stopped"


async def test_an_unknown_environment_is_not_found(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)

    assert (await client.post(console_url(project, "nope"), json={})).status_code == 404


async def test_a_server_that_has_not_said_it_can_is_not_asked(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport, capable=False)

    response = await client.post(console_url(project), json={})

    assert response.status_code == 409
    assert response.json()["code"] == "console_unsupported"
    assert fake_transport.requests == []


async def test_claude_opens_where_the_server_has_the_operator_for_that_odoo(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, agent, project = await console_ready(factory, fake_transport)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=CAPABLE)
    fake_transport.replies["query.environments"] = {"environments": [OPERATOR_READY]}

    response = await client.post(console_url(project), json={"tool": "claude"})

    assert response.status_code == 201
    assert fake_transport.requests[-1][2]["tool"] == "claude"
    assert (await ConsoleSessionModel.get(id=response.json()["session_id"])).tool == "claude"


async def test_the_ai_is_told_the_language_the_dashboard_is_in(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)

    opened = await client.post(console_url(project), json={"tool": "claude", "language": "es"})
    refused = await client.post(console_url(project), json={"tool": "claude", "language": "es; rm -rf /"})

    assert opened.status_code == 201
    assert fake_transport.requests[-1][2]["language"] == "es"
    assert refused.status_code == 422


async def test_an_operator_tool_waits_for_its_image(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The server announces each Odoo version's operator once it has pulled it."""
    _, agent, project = await console_ready(factory, fake_transport)
    await AgentModel.filter(id=agent.id).update(announced_capabilities="console/1 operator/18.0")
    fake_transport.replies["query.environments"] = {"environments": [OPERATOR_READY]}

    response = await client.post(console_url(project), json={"tool": "shell"})

    assert response.status_code == 409
    assert response.json()["code"] == "console_operator_unavailable"
    assert [kind for _, kind, _ in fake_transport.requests] == ["query.environments"]


async def test_an_environment_without_a_repository_still_takes_an_ai_session(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Asked for no mode, it opens in functional mode: the operator decides that, not this side."""
    _, agent, project = await console_ready(factory, fake_transport)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=CAPABLE)
    fake_transport.replies["query.environments"] = {"environments": [{**OPERATOR_READY, "has_repository": False}]}

    response = await client.post(console_url(project), json={"tool": "opencode"})

    assert response.status_code == 201
    assert fake_transport.requests[-1][2]["tool"] == "opencode"


async def test_a_refusal_from_the_server_is_recorded(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    fake_transport.errors["console.open"] = AgentError("this server already has 8 consoles open")

    response = await client.post(console_url(project), json={})

    assert response.status_code == 409
    session = await ConsoleSessionModel.all().get()
    assert session is not None
    assert session.end_reason == "refused"
    assert "8 consoles" in session.error


async def test_an_unreachable_server_is_said_so(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    fake_transport.offline = True

    assert (await client.post(console_url(project), json={})).status_code == 503


async def test_the_owner_renews_their_credentials(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]

    response = await client.post(f"{console_url(project)}/{session}/credentials")

    assert response.status_code == 200
    assert response.json()["session_id"] == session


async def test_nobody_else_can_renew_a_session(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Another admin of the same project included: holding a session is personal."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(announced_capabilities=CAPABLE)
    project = await factory.project(owner, agent, org_id=organization.id)
    fake_transport.replies["query.environments"] = {"environments": [RUNNING_DEVELOPMENT]}
    fake_transport.replies["console.open"] = {"accepted": True}
    session = (await client.post(console_url(project), json={})).json()["session_id"]

    other_admin = await factory.signed_in_user("other@example.com")
    await factory.org_member(organization, other_admin, OrgRole.ADMIN)

    assert (await client.post(f"{console_url(project)}/{session}/credentials")).status_code == 404
    assert (await client.delete(f"{console_url(project)}/{session}")).status_code == 404


async def test_closing_asks_the_server(client: AsyncClient, factory: Factory, fake_transport: FakeTransport) -> None:
    _, agent, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]

    response = await client.delete(f"{console_url(project)}/{session}")

    assert response.status_code == 204
    assert fake_transport.requests[-1][:2] == (agent.agent_id, "console.close")


async def test_closing_a_session_on_an_unreachable_server_still_ends_it(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """No server, no exit event: the row is closed here or it stays open forever."""
    _, _, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]
    fake_transport.offline = True

    await client.delete(f"{console_url(project)}/{session}")

    row = await ConsoleSessionModel.get(id=session)
    assert row.end_reason == "unreachable"


async def test_recent_sessions_are_listed(client: AsyncClient, factory: Factory, fake_transport: FakeTransport) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]

    listed = (await client.get(console_url(project))).json()

    assert [entry["id"] for entry in listed] == [session]
    assert listed[0]["open"] is True


def exit_message(agent_id: str, session_id: str) -> FakeMessage:
    event = ConsoleEvent(type=ConsoleEventType.EXIT, reason="closed", exit_code=0)
    return FakeMessage(f"console.{agent_id}.{session_id}.evt", msgspec.json.encode(event))


async def test_the_agents_exit_event_closes_the_row(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, agent, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]
    listener = ConsoleEventListener(fake_transport, ConsoleSessionRepository())

    await listener.on_message(exit_message(agent.agent_id, session))

    row = await ConsoleSessionModel.get(id=session)
    assert row.end_reason == "closed"
    assert row.exit_code == 0


async def test_another_agent_cannot_close_the_row(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, _, project = await console_ready(factory, fake_transport)
    session = (await client.post(console_url(project), json={})).json()["session_id"]
    listener = ConsoleEventListener(fake_transport, ConsoleSessionRepository())

    await listener.on_message(exit_message("agent-impostor", session))

    assert (await ConsoleSessionModel.get(id=session)).ended_at is None


async def test_a_heartbeat_records_what_the_server_can_do(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    agent = await factory.agent()
    listener = HeartbeatListener(
        fake_transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    beat = AgentHeartbeat(agent_id=agent.agent_id, region="eu", capabilities=["console/1"])

    await listener.on_message(FakeMessage(f"agents.{agent.agent_id}.heartbeat", msgspec.json.encode(beat)))

    assert (await AgentModel.get(id=agent.id)).announced_capabilities == "console/1"
