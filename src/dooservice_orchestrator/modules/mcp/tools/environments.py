from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.environments.api import (
    EnvironmentConfigResponse,
    EnvironmentListing,
    EnvironmentLoadResponse,
    EnvironmentSnapshots,
)
from dooservice_orchestrator.modules.environments.errors import EnvironmentNotFoundError
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import DomainState

from ..access import ToolAccess
from ..constants import MEGABYTE
from ..domain import Grant
from .hints import READS


class EnvironmentTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.list_environments,
            name="list_environments",
            title="List environments",
            description=(
                "List a project's environments (production, staging, development): each one's id, name, "
                "mode, branch, commit, state, Odoo version and domain. domain is always the address it "
                "answers at; custom_domain is its own domain and how its check stands, or null. stale says "
                "the server did not answer and these are the last known."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.describe_environment,
            name="describe_environment",
            title="Describe an environment",
            description=(
                "Say everything Dooservice knows of one environment: its mode, branch and commit, whether"
                " it runs, its domains, workers, timezone, language and whether it backs up by itself."
            ),
            annotations=READS,
        )

    async def listing(self, project_id: uuid.UUID) -> tuple[Grant, ProjectAccess, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_READ)
        listing = EnvironmentListing(AgentQueries(self.access.transport), AgentRepository(), EnvironmentSnapshots())
        return grant, access, await listing.of(access)

    async def list_environments(self, project_id: uuid.UUID) -> dict[str, Any]:
        grant, access, listed = await self.listing(project_id)
        await self.access.record(grant, access, "list_environments")
        return {
            "environments": [
                {
                    "id": str(environment.id),
                    "name": environment.name,
                    "mode": str(environment.mode),
                    "branch": environment.branch,
                    "commit": environment.commit,
                    "state": str(environment.runtime_state),
                    "odoo_version": environment.odoo_version,
                    "domain": self.address(environment.config),
                    "custom_domain": self.custom_domain(environment.config),
                    "load": self.load(environment.load),
                }
                for environment in listed.environments
            ],
            "stale": listed.stale,
            "server_online": listed.agent_online,
        }

    @staticmethod
    def load(load: EnvironmentLoadResponse | None) -> dict[str, Any] | None:
        """Memory in megabytes, CPU as a share of one core, restarts over the last hour."""
        if load is None:
            return None
        return {
            "container": load.container_status,
            "health": load.health or None,
            "memory_mb": round(load.memory_bytes / MEGABYTE),
            "memory_limit_mb": round(load.memory_limit_bytes / MEGABYTE) or None,
            "cpu_percent": load.cpu_percent,
            "restarts_last_hour": load.restarts,
            "killed_for_memory": load.oom_killed,
            "requests_last_hour": load.requests,
            "server_errors_last_hour": load.server_errors,
            "p95_response_ms": load.p95_ms or None,
        }

    @staticmethod
    def address(config: EnvironmentConfigResponse) -> str:
        """A custom domain once it is verified; until then the platform's, which still answers."""
        custom = config.custom_domain
        return custom.domain if custom is not None and custom.status == DomainState.VERIFIED else config.primary_domain

    @staticmethod
    def custom_domain(config: EnvironmentConfigResponse) -> dict[str, str] | None:
        custom = config.custom_domain
        return None if custom is None else {"domain": custom.domain, "status": str(custom.status)}

    async def describe_environment(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant, access, listed = await self.listing(project_id)
        found = next((environment for environment in listed.environments if environment.id == environment_id), None)
        if found is None:
            raise EnvironmentNotFoundError(str(environment_id))
        await self.access.record(grant, access, "describe_environment", str(environment_id))
        return found.model_dump(mode="json") | {"stale": listed.stale, "server_online": listed.agent_online}
