from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.access.errors import PermissionDeniedError, ProjectNotFoundError

from ..access import ToolAccess
from .hints import READS


class ProjectTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.list_projects,
            name="list_projects",
            title="List projects",
            description=(
                "List the Dooservice projects you were given access to: each one's id, name, Odoo version"
                " and region, and your role in it."
            ),
            annotations=READS,
        )

    async def list_projects(self) -> dict[str, Any]:
        grant = await self.access.grant()
        projects = []
        for project_id in grant.project_ids:
            try:
                access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
            except (ProjectNotFoundError, PermissionDeniedError):
                continue
            mapping = access.mapping
            projects.append(
                {
                    "id": str(mapping.project_id),
                    "name": mapping.project_name,
                    "odoo_version": mapping.odoo_version,
                    "region": mapping.region,
                    "role": str(access.membership.role),
                }
            )
        return {"projects": projects}
