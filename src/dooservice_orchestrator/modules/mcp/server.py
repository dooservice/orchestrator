"""The MCP server agents call: Dooservice's tools, behind the OAuth of `provider`."""

from __future__ import annotations

from typing import Any

from dooservice_transport.errors import AgentError
from fastapi import FastAPI
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult
from pydantic import AnyHttpUrl
from spica.config.config import Config
from spica.errors.errors import DomainError
from spica.modules.ports import Ports
from starlette.applications import Starlette

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.bus.constants import AGENT_ERROR

from .access import ToolAccess
from .config import McpConfig
from .constants import DEFAULT_SCOPES, MCP_PATH, SCOPE_READ, VALID_SCOPES
from .provider import DooserviceAuthorization
from .tools.backups import BackupTools
from .tools.deployments import DeploymentTools
from .tools.environments import EnvironmentTools
from .tools.failures import FailureTools
from .tools.infrastructure import InfrastructureTools
from .tools.jobs import JobTools
from .tools.logs import LogTools
from .tools.odoo import OdooTools
from .tools.projects import ProjectTools
from .tools.proposals import ProposalTools
from .tools.work import WorkTools
from .tools.workspaces import WorkspaceTools

#: What a client reads of the server when it connects.
INSTRUCTIONS = (
    "Dooservice runs Odoo for consultancies: projects, each with production, staging and development "
    "environments on the customer's own server. Start with list_projects, then list_environments; "
    "explain_failure gathers why something failed. A connection allowed to work also clones, deploys "
    "branches, rebuilds, starts and stops in development and staging, and backs up any environment; "
    "production is never changed here: clone it and work on the copy. A connection allowed to propose "
    "asks a person to restore, roll back or rebuild production with propose_production_action. Every "
    "change is a job: follow it with follow_job, and delete the temporary copies you made when done."
)


class RefusingServer(MCPServer):
    """Tells the agent why Dooservice refused a call, as the panel tells a person, by its code
    and reason. Any other failure stays the SDK's plain message, its details on the server."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except UnexpectedToolError as failure:
            refusal = failure.__cause__
            if isinstance(refusal, DomainError):
                raise ToolError(f"{refusal.code}: {refusal}") from refusal
            if isinstance(refusal, AgentError):
                raise ToolError(f"{refusal.code or AGENT_ERROR}: {refusal}") from refusal
            raise


class DooserviceMcp:
    """Built once at start-up; `app` answers on the MCP host only."""

    def __init__(self, app: FastAPI, config: McpConfig, panel_url: str) -> None:
        resource_url = f"{config.issuer}{MCP_PATH}"
        cipher = TokenCipher.of(Ports.of(app).get(Config))
        self.server = RefusingServer(
            "Dooservice",
            instructions=INSTRUCTIONS,
            auth_server_provider=DooserviceAuthorization(panel_url, cipher, resource_url),
            auth=AuthSettings(
                issuer_url=AnyHttpUrl(config.issuer),
                resource_server_url=AnyHttpUrl(resource_url),
                validate_token_resource=True,
                client_registration_options=ClientRegistrationOptions(
                    enabled=True, valid_scopes=list(VALID_SCOPES), default_scopes=list(DEFAULT_SCOPES)
                ),
                revocation_options=RevocationOptions(enabled=True),
                required_scopes=[SCOPE_READ],
            ),
        )
        access = ToolAccess(app)
        for tools in (
            ProjectTools(access),
            EnvironmentTools(access),
            LogTools(access),
            FailureTools(access),
            InfrastructureTools(access),
            DeploymentTools(access),
            BackupTools(access),
            JobTools(access),
            WorkTools(access),
            ProposalTools(access),
            OdooTools(access),
            WorkspaceTools(access),
        ):
            tools.register(self.server)
        self.app: Starlette = self.server.streamable_http_app(
            streamable_http_path=MCP_PATH, stateless_http=True, json_response=True, host=config.host
        )
