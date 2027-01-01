"""An agent connects to Dooservice through MCP with a person's consent, and sees only what
that person chose, and only while they let it.

The agent signs in with OAuth (its own registration, PKCE, the panel's consent page), and
every call is checked again: the grant names the projects, the person's role decides what
may be read, revoking ends it at once, and an organization can turn agents off.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlparse
import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
from spica.config.config import Config

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.models import PublishedHostnameModel
from dooservice_orchestrator.modules.mcp.config import McpConfig
from dooservice_orchestrator.modules.mcp.models import OdooAuthorizationModel
from dooservice_orchestrator.modules.resources.models import ProjectResourcesModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMailer, FakeTransport
from dooservice_orchestrator.testing.harness import AppHarness
from dooservice_protocol import AgentCapability

MCP = "https://mcp.test"
CALLBACK = "http://127.0.0.1:9999/callback"
ENVIRONMENT = "3f8a690e-6cd1-4596-8e20-9eae3a8847c9"
PRODUCTION = "9b2d4c1e-7a3f-4e5b-8c6d-1f2e3a4b5c6d"


@pytest.fixture
def config() -> Config:
    config = AppHarness.default_config()
    config.sections[McpConfig] = McpConfig(enabled=True, public_url=MCP)
    return config


class Agent:
    """An MCP client as Claude or Cursor is one: it registers, sends the person to consent,
    exchanges the code with its verifier, and calls tools with the token."""

    def __init__(self, app: FastAPI, panel: AsyncClient) -> None:
        self.mcp = AsyncClient(transport=ASGITransport(app=app), base_url=MCP)
        self.panel = panel
        self.token = ""
        self.refresh = ""
        self.client_id = ""
        self.calls = 0

    async def connect(self, org_id: str, project_ids: list[str], level: str = "read") -> None:
        registered = await self.mcp.post(
            "/register",
            json={"redirect_uris": [CALLBACK], "client_name": "Claude", "token_endpoint_auth_method": "none"},
        )
        client_id = self.client_id = registered.json()["client_id"]
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        authorize = await self.mcp.get(
            "/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": CALLBACK,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "s",
                "scope": "read",
            },
        )
        request_id = parse_qs(urlparse(authorize.headers["location"]).query)["request"][0]
        asked = await self.panel.get(f"/api/v2/mcp/requests/{request_id}")
        assert asked.status_code == 200, asked.text
        assert asked.json()["client_name"] == "Claude"
        approved = await self.panel.post(
            f"/api/v2/mcp/requests/{request_id}/approve",
            json={"org_id": org_id, "project_ids": project_ids, "level": level},
        )
        assert approved.status_code == 200, approved.text
        back = parse_qs(urlparse(approved.json()["redirect_url"]).query)
        assert back["state"] == ["s"]
        token = await self.mcp.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": back["code"][0],
                "redirect_uri": CALLBACK,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert token.status_code == 200, token.text
        self.token = token.json()["access_token"]
        self.refresh = token.json()["refresh_token"]

    async def renew(self) -> str:
        """The next access token; the one it replaces is returned so a test can try it."""
        renewed = await self.mcp.post(
            "/token", data={"grant_type": "refresh_token", "refresh_token": self.refresh, "client_id": self.client_id}
        )
        assert renewed.status_code == 200, renewed.text
        replaced, self.token, self.refresh = self.token, renewed.json()["access_token"], renewed.json()["refresh_token"]
        return replaced

    async def call(self, tool: str, **arguments: object) -> tuple[int, dict]:
        self.calls += 1
        answer = await self.mcp.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-06-18",
            },
            json={
                "jsonrpc": "2.0",
                "id": self.calls,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
        )
        return answer.status_code, answer.json() if answer.status_code == 200 else {}

    @staticmethod
    def result(answer: dict) -> dict:
        return json.loads(answer["result"]["content"][0]["text"])


async def setup(factory: Factory, fake_transport: FakeTransport) -> tuple[str, str, str]:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(owner_org_id=org.id)
    chosen = await factory.project(owner, agent, name="acme", org_id=org.id)
    other = await factory.project(owner, agent, name="globex", org_id=org.id)
    fake_transport.replies["query.environments"] = {
        "environments": [
            {"id": ENVIRONMENT, "mode": "development", "config": {"primary_domain": "acme.dooservice.sh"}},
            {"id": PRODUCTION, "mode": "production", "config": {"primary_domain": "acme.example.com"}},
        ]
    }
    return str(org.id), str(chosen.project_id), str(other.project_id)


async def test_an_agent_without_a_token_is_told_where_to_sign_in(app: FastAPI, client: AsyncClient) -> None:
    answer = await Agent(app, client).mcp.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert answer.status_code == 401
    assert f"{MCP}/.well-known/oauth-protected-resource/mcp" in answer.headers["www-authenticate"]


async def test_an_agent_sees_only_the_projects_the_person_chose(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, other = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen])

    status, listed = await agent.call("list_projects")
    assert status == 200
    assert [project["id"] for project in Agent.result(listed)["projects"]] == [chosen]

    status, environments = await agent.call("list_environments", project_id=chosen)
    assert ENVIRONMENT in {environment["id"] for environment in Agent.result(environments)["environments"]}

    status, refused = await agent.call("list_environments", project_id=other)
    assert refused["result"]["isError"]


async def test_revoking_a_connection_or_turning_agents_off_stops_the_next_call(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen])

    closed = await client.put(f"/api/v2/orgs/{org_id}/mcp", json={"enabled": False})
    assert closed.status_code == 200
    assert closed.json()["enabled"] is False
    _, refused = await agent.call("list_projects")
    assert refused["result"]["isError"]

    await client.put(f"/api/v2/orgs/{org_id}/mcp", json={"enabled": True})
    grant = (await client.get("/api/v2/mcp/grants")).json()[0]
    assert (await client.delete(f"/api/v2/mcp/grants/{grant['id']}")).status_code == 204
    status, _ = await agent.call("list_projects")
    assert status == 401


async def test_renewing_a_token_ends_the_one_it_replaces(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen])

    replaced = await agent.renew()
    status, _ = await agent.call("list_projects")
    agent.token = replaced
    old_status, _ = await agent.call("list_projects")

    assert status == 200
    assert old_status == 401


async def test_an_agent_works_in_development_only_when_allowed_and_never_in_production(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen])
    _, refused = await agent.call("start_environment", project_id=chosen, environment_id=ENVIRONMENT)
    assert refused["result"]["isError"]
    assert "mcp_level_required" in refused["result"]["content"][0]["text"]

    await agent.connect(org_id, [chosen], level="work")
    assert [grant["level"] for grant in (await client.get("/api/v2/mcp/grants")).json()] == ["work"]
    _, production = await agent.call("stop_environment", project_id=chosen, environment_id=PRODUCTION)
    assert production["result"]["isError"]
    assert "mcp_production_closed" in production["result"]["content"][0]["text"]

    status, started = await agent.call("start_environment", project_id=chosen, environment_id=ENVIRONMENT)
    assert status == 200
    assert Agent.result(started)["job_id"]


async def test_an_agent_proposes_on_production_and_runs_nothing_until_an_admin_approves(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport, mailer: FakeMailer
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen], level="propose")

    _, staging = await agent.call(
        "propose_production_action", project_id=chosen, environment_id=ENVIRONMENT, action="rebuild", reason="x"
    )
    assert "mcp_not_production" in staging["result"]["content"][0]["text"]

    status, proposed = await agent.call(
        "propose_production_action",
        project_id=chosen,
        environment_id=PRODUCTION,
        action="rebuild",
        reason="the last deploy left a stale asset bundle",
    )
    assert status == 200
    proposal = Agent.result(proposed)
    assert proposal["state"] == "pending"
    assert any("/mcp/proposals/" in html for _, _, html in mailer.messages)
    dispatched = len(fake_transport.dispatches)

    waiting = (await client.get("/api/v2/mcp/proposals")).json()
    assert [item["id"] for item in waiting] == [proposal["proposal_id"]]
    assert waiting[0]["can_decide"]

    approved = await client.post(f"/api/v2/mcp/proposals/{proposal['proposal_id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "approved"
    assert approved.json()["job_id"]
    assert len(fake_transport.dispatches) == dispatched + 1

    again = await client.post(f"/api/v2/mcp/proposals/{proposal['proposal_id']}/reject")
    assert again.status_code == 409
    _, followed = await agent.call("get_proposal", proposal_id=proposal["proposal_id"])
    assert Agent.result(followed)["state"] == "approved"


async def test_an_agent_reads_odoo_as_the_person_once_they_authorize_and_never_changes_production(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The first read answers with the link to authorize in Odoo; once Odoo says who accepted it,
    reads run as that Odoo user and the record says who it was."""
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent_row = await AgentModel.first()
    assert agent_row is not None
    await AgentModel.all().update(announced_capabilities=str(AgentCapability.ODOO_AS_USER))
    await PublishedHostnameModel.create(
        label="acme",
        fqdn="acme.dooservice.sh",
        owner_kind=str(HostnameOwner.ENVIRONMENT),
        owner_id=ENVIRONMENT,
        project_id=uuid.UUID(chosen),
        agent_pk=agent_row.id,
    )
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen], level="work")

    _, first = await agent.call("odoo_search_read", project_id=chosen, environment_id=ENVIRONMENT, model="res.partner")
    told = first["result"]["content"][0]["text"]
    assert "mcp_odoo_authorization_needed" in told
    pending = await OdooAuthorizationModel.get(environment_id=ENVIRONMENT)
    path = f"/api/v2/mcp/odoo-authorize/{pending.request}"
    assert path in told
    opened = await client.get(path)
    assert opened.status_code == 303
    assert opened.headers["location"].startswith("https://acme.dooservice.sh/_dooservice/authorize?token=")

    fake_transport.replies["query.odoo"] = {
        "ok": True,
        "answer": {"uid": 7, "login": "maria", "name": "María", "count": 1, "records": [{"id": 7}]},
    }
    status, read = await agent.call(
        "odoo_search_read", project_id=chosen, environment_id=ENVIRONMENT, model="res.partner"
    )
    assert status == 200
    assert Agent.result(read)["records"] == [{"id": 7}]
    authorization = await OdooAuthorizationModel.get(environment_id=ENVIRONMENT)
    assert (authorization.odoo_uid, authorization.odoo_login) == (7, "maria")

    _, closed = await agent.call("odoo_models", project_id=chosen, environment_id=PRODUCTION)
    assert "mcp_production_data_closed" in closed["result"]["content"][0]["text"]
    _, written = await agent.call(
        "odoo_call", project_id=chosen, environment_id=PRODUCTION, model="res.partner", method="write"
    )
    assert "mcp_production_closed" in written["result"]["content"][0]["text"]


async def test_an_agent_works_on_code_in_a_workspace_of_its_own_and_never_on_production(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    await AgentModel.all().update(announced_capabilities=str(AgentCapability.WORKSPACES))
    fake_transport.replies["workspace.write"] = {"answer": {"path": "addons/x.py", "written": 2}}
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen], level="work")

    _, production = await agent.call("workspace_open", project_id=chosen, environment_id=PRODUCTION)
    assert "mcp_production_closed" in production["result"]["content"][0]["text"]

    status, opened = await agent.call("workspace_open", project_id=chosen, environment_id=ENVIRONMENT)
    assert status == 200
    workspace = Agent.result(opened)
    assert workspace["branch"].startswith("dooservice/agent-")
    _, written = await agent.call("workspace_write", workspace_id=workspace["workspace_id"], path="addons/x.py")
    assert Agent.result(written)["written"] == 2

    _, unknown = await agent.call("workspace_diff", workspace_id="00000000-0000-0000-0000-000000000000")
    assert "mcp_workspace_not_found" in unknown["result"]["content"][0]["text"]


async def test_explain_failure_gathers_the_lines_of_the_log_worth_reading(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    org_id, chosen, _ = await setup(factory, fake_transport)
    log = [f"2026-11-10 INFO odoo: loading {number}" for number in range(50)]
    log += [
        "2026-11-10 ERROR odoo.modules.registry: Failed to load registry",
        "Traceback (most recent call last):",
        '  File "/odoo/models.py", line 12, in load',
        "ParseError: Field insurer_id does not exist",
        "2026-11-10 INFO odoo: shutting down",
    ]
    fake_transport.replies["env.logs"] = {"logs": "\n".join(log), "lines": len(log)}
    fake_transport.replies["query.deployments"] = {"deployments": []}
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen])

    status, explained = await agent.call("explain_failure", project_id=chosen, environment_id=ENVIRONMENT)
    assert status == 200
    errors = Agent.result(explained)["log"]["errors"]
    assert "ParseError: Field insurer_id does not exist" in errors
    assert "2026-11-10 INFO odoo: loading 10" not in errors


async def test_an_agent_proposes_production_workers_and_the_change_waits_for_the_window(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport, mailer: FakeMailer
) -> None:
    """Workers are production's alone, so resizing is always a proposal; approved, it waits for the
    server's maintenance window like the panel's own, and dispatches nothing now."""
    org_id, chosen, _ = await setup(factory, fake_transport)
    agent = Agent(app, client)
    await agent.connect(org_id, [chosen], level="propose")

    _, proposed = await agent.call(
        "resize_workers", project_id=chosen, environment_id=PRODUCTION, workers=2, reason="slow every afternoon"
    )
    proposal = Agent.result(proposed)
    assert (proposal["action"], proposal["current"]) == ("resize", 1)
    dispatched = len(fake_transport.dispatches)

    approved = await client.post(f"/api/v2/mcp/proposals/{proposal['proposal_id']}/approve")

    assert approved.status_code == 200, approved.text
    assert approved.json()["workers"] == 2
    assert (await ProjectResourcesModel.get(project_id=chosen)).pending_workers == 2
    assert len(fake_transport.dispatches) == dispatched
