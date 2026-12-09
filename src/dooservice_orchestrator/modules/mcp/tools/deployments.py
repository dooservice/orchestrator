from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.environments.api import DeploymentHistory
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort

from ..access import ToolAccess
from .hints import READS


class DeploymentTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.list_deployments,
            name="list_deployments",
            title="List an environment's deployments",
            description=(
                "List the deployments of an environment, newest first: when, by whom, from which commit "
                "to which, on which branch, whether it worked, and the commit's message and author. "
                "unavailable says the server did not answer."
            ),
            annotations=READS,
        )

    async def list_deployments(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.DEPLOYMENT_READ)
        await self.access.environment(access, str(environment_id))
        history = DeploymentHistory(AgentQueries(self.access.transport), self.access.ports.get(GitHubIntegrationPort))
        answer = await history.of(access, str(environment_id))
        await self.access.record(grant, access, "list_deployments", str(environment_id))
        return answer.model_dump(mode="json")
