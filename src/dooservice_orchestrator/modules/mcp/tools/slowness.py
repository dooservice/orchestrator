"""Why an environment is slow, in one answer: what its container consumes, what the proxy
served it over the last hour, the statements that took its database's time and the large
tables it reads without an index."""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol.jobs import JobKind

from ..access import ToolAccess
from ..constants import MEGABYTE, SLOWNESS_TIMEOUT_SECONDS, SLOWNESS_TOP_TABLES
from .hints import READS


class SlownessTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.explain_slowness,
            name="explain_slowness",
            title="Explain slowness",
            description=(
                "Gather why an environment is slow: its CPU and memory against its limit, requests, server errors "
                "and the 95th percentile response time over the last hour, the twenty statements that took its "
                "database the most time (pg_stat_statements), the large tables read whole more often than through "
                "an index, and its heaviest tables. Start here when someone says Odoo is slow; propose the index "
                "or the code change in a workspace and try it on a copy."
            ),
            annotations=READS,
        )

    async def explain_slowness(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        target = str(environment_id)
        await self.access.environment(access, target)
        report = await self.access.transport.request_agent(
            access.agent_id,
            str(JobKind.QUERY_DB_HEALTH),
            {"environment_id": target},
            timeout=SLOWNESS_TIMEOUT_SECONDS,
        )
        await self.access.record(grant, access, "explain_slowness", target)
        return {
            "load": await self.load(access.project_id, environment_id),
            "slow_statements": report.get("slow_statements", []),
            "scanned_tables": report.get("scanned_tables", []),
            "heaviest_tables": report.get("tables", [])[:SLOWNESS_TOP_TABLES],
            "database_bytes": report.get("total_bytes", 0),
            "statements_note": report.get("statements_error") or None,
        }

    @staticmethod
    async def load(project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any] | None:
        reading = next(
            (
                each
                for each in await UsageRepository().current_for_project(project_id)
                if each.environment_id == environment_id
            ),
            None,
        )
        if reading is None or not reading.container_status:
            return None
        return {
            "container": reading.container_status,
            "cpu_percent": reading.cpu_percent,
            "memory_mb": round(reading.memory_bytes / MEGABYTE),
            "memory_limit_mb": round(reading.memory_limit_bytes / MEGABYTE) or None,
            "workers": reading.workers,
            "requests_last_hour": reading.requests,
            "server_errors_last_hour": reading.server_errors,
            "p95_response_ms": reading.p95_ms or None,
        }
