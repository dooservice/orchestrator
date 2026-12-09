from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.bus.api import AgentQueries

from ..access import ToolAccess
from ..constants import DEFAULT_LOG_LINES, MAX_LOG_LINES
from .hints import READS


class LogTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.read_logs,
            name="read_logs",
            title="Read an environment's logs",
            description=(
                f"Read the last lines of an environment's Odoo log, {DEFAULT_LOG_LINES} unless told, at "
                f"most {MAX_LOG_LINES}: tracebacks, module loading, warnings. The server is asked live; it"
                f" fails when the server does not answer."
            ),
            annotations=READS,
        )

    async def read_logs(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, lines: int = DEFAULT_LOG_LINES
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_LOGS)
        await self.access.environment(access, str(environment_id))
        tail = max(1, min(lines, MAX_LOG_LINES))
        reply = await AgentQueries(self.access.transport).logs(access.agent_id, str(environment_id), tail)
        await self.access.record(grant, access, "read_logs", str(environment_id), {"lines": tail})
        return {"logs": reply.logs, "lines": reply.lines}
