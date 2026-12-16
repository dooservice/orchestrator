"""How production holds up: its load over time, its server, its alerts and errors, the week, and
resizing it, which a person approves."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from typing import Any, Literal
import uuid

from dooservice_kernel.validated import Description
from mcp.server.mcpserver import MCPServer
import msgspec

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import DiskPace, MetricsHistory
from dooservice_orchestrator.modules.alerts.api import AlertRepository, WeeklyReports
from dooservice_orchestrator.modules.alerts.domain import AlertKind
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.resources.api import (
    AgentCapacity,
    LoadHistory,
    LoadSummaries,
    ProjectResources,
    UsageRepository,
)
from dooservice_orchestrator.modules.resources.domain import UsageReading
from dooservice_protocol import EnvironmentMode

from ..access import ToolAccess
from ..constants import LOG_ERRORS_LINES
from ..domain import GrantLevel, ProposalAction
from ..errors import McpNotProductionError
from ..log_errors import LogErrors
from ..proposals import Proposals
from .hints import READS, WORKS
from .proposals import WAIT, ProposalTools

Period = Literal["day", "week", "month", "year"]
Tier = Literal[1, 2, 4, 8]

PERIOD_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


class InfrastructureTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.usage_history,
            name="usage_history",
            title="An environment's load over time",
            description=(
                "An environment's requests, server errors, p95 response time, memory peak, mean CPU (100 is one core), "
                "restarts and kills for memory, and database and files sizes: hour by hour for a day, a week or a "
                "month, day by day for a year, with the period added up and the container's memory ceiling."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.server_health,
            name="server_health",
            title="The project's server",
            description=(
                "The server a project runs on: whether it reports, its CPU, memory and disk now, the days until its "
                "disk is full at its last week's pace, the memory promised to its instances, its maintenance window, "
                "and each of the project's environments with its memory against its ceiling."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.list_alerts,
            name="list_alerts",
            title="Open alerts",
            description=(
                "The alerts open now on the project's server and environments: what is wrong, how serious, since "
                "when, and its figures. Errors, slowness, memory at its limit, a disk filling, a server down."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.log_errors,
            name="log_errors",
            title="An environment's errors",
            description=(
                f"The errors and critical lines of the last {LOG_ERRORS_LINES} lines of an environment's Odoo log, "
                "grouped by what they say, the most frequent first, each with its count, when it happened first "
                "and last, and its latest traceback. Read it before read_logs when something fails."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.weekly_report,
            name="weekly_report",
            title="The last seven days",
            description=(
                "Each production environment of a project over the last seven days: requests, server errors, the "
                "slowest p95, memory peak against its ceiling, mean CPU, database and files with their growth, "
                "restarts and alerts, and how many workers it needs, with the reason."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.resize_workers,
            name="resize_workers",
            title="Propose production's workers",
            description=(
                "Ask a person to give production 1, 2, 4 or 8 workers; weekly_report says what it needs. Approved, "
                "it is applied in the server's maintenance window, when nobody is working. Give the reason they "
                f"will read. {WAIT}"
            ),
            annotations=WORKS,
        )

    async def usage_history(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, period: Period = "week"
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        await self.access.environment(access, str(environment_id))
        today = datetime.now(UTC).date()
        totals = await LoadSummaries.of([environment_id], today - timedelta(days=PERIOD_DAYS[period]), today)
        reading = await self.reading(access.project_id, environment_id)
        return {
            "period": period,
            "memory_limit_bytes": reading.memory_limit_bytes if reading else 0,
            "total": msgspec.to_builtins(totals[environment_id]) if environment_id in totals else None,
            "points": await LoadHistory.of(access.project_id, environment_id, period),
        }

    async def server_health(self, project_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        agent = access.agent
        week = await MetricsHistory.since(agent.id, datetime.now(UTC) - timedelta(days=7))
        capacity = await AgentCapacity().of(agent.id)
        left = DiskPace.days_left(agent, week)
        window = agent.update_schedule.maintenance_window
        return {
            "server": agent.name or agent.agent_id,
            "online": agent.online,
            "last_seen": agent.last_seen.isoformat() if agent.last_seen else None,
            "cpu_percent": agent.cpu_percent,
            "memory_used_gb": agent.mem_used_gb,
            "memory_total_gb": agent.mem_total_gb,
            "memory_promised_gb": capacity.memory_guaranteed_gb,
            "memory_promisable_gb": capacity.memory_allocatable_gb,
            "disk_used_gb": agent.disk_used_gb,
            "disk_total_gb": agent.disk_total_gb,
            "disk_grows_gb_a_day": round(DiskPace.per_day_gb(week), 2),
            "disk_full_in_days": round(left) if left is not None else None,
            "services_down": agent.infrastructure_down,
            "maintenance_window": {
                "from_hour": window.start_hour,
                "to_hour": window.end_hour,
                "timezone": agent.update_schedule.timezone or agent.platform.system_timezone or "UTC",
            },
            "environments": [
                {
                    "environment_id": str(reading.environment_id),
                    "name": reading.environment_name,
                    "mode": reading.mode,
                    "state": reading.runtime_state,
                    "workers": reading.workers,
                    "memory_bytes": reading.memory_bytes,
                    "memory_limit_bytes": reading.memory_limit_bytes,
                    "cpu_percent": reading.cpu_percent,
                }
                for reading in await UsageRepository().current_for_project(access.project_id)
            ],
        }

    async def list_alerts(self, project_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        open_now = await AlertRepository().open_for_orgs([grant.org_id], agent_id=access.agent.id)
        return {
            "alerts": [
                {
                    "kind": alert.kind,
                    "severity": str(AlertKind(alert.kind).severity) if alert.kind in AlertKind else None,
                    "subject": alert.subject,
                    "environment_id": str(alert.environment_id) if alert.environment_id else None,
                    "since": alert.occurred_at.isoformat(),
                    "figures": self.figures(alert.detail),
                }
                for alert in open_now
                if alert.project_id in (None, access.project_id)
            ]
        }

    async def log_errors(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_LOGS)
        await self.access.environment(access, str(environment_id))
        reply = await AgentQueries(self.access.transport).logs(access.agent_id, str(environment_id), LOG_ERRORS_LINES)
        errors = LogErrors().grouped(reply.logs.splitlines())
        await self.access.record(grant, access, "log_errors", str(environment_id), {"errors": len(errors)})
        return {"lines_read": reply.lines, "errors": [msgspec.to_builtins(error) for error in errors]}

    async def weekly_report(self, project_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.PROJECT_READ)
        today = datetime.now(UTC).date()
        report = await WeeklyReports().of(grant.org_id, today - timedelta(days=7), today - timedelta(days=1))
        mine = [environment for environment in report.environments if environment.project_id == access.project_id]
        return msgspec.to_builtins(msgspec.structs.replace(report, environments=mine, server_alerts=0))

    async def resize_workers(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, workers: Tier, reason: Description
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, ProposalAction.RESIZE.permission, GrantLevel.PROPOSE)
        target = str(environment_id)
        if await self.access.environment(access, target) is not EnvironmentMode.PRODUCTION:
            raise McpNotProductionError()
        resources = ProjectResources()
        current = (await resources.of(access.project_id)).production_workers
        if workers > current:
            (await resources.capacity_for(access.project_id)).check(workers, replacing=current)
        proposal = await Proposals(self.access.app).propose(
            grant, access, target, ProposalAction.RESIZE, reason, workers=workers
        )
        return ProposalTools(self.access).answer(proposal) | {"current": current, "next": WAIT}

    @staticmethod
    async def reading(project_id: uuid.UUID, environment_id: uuid.UUID) -> UsageReading | None:
        readings = await UsageRepository().current_for_project(project_id)
        return next((each for each in readings if each.environment_id == environment_id), None)

    @staticmethod
    def figures(detail: str) -> dict[str, Any]:
        """An alert's detail is JSON figures; an old one may be a sentence, kept as it is."""
        try:
            found = json.loads(detail) if detail else {}
        except ValueError:
            return {"detail": detail}
        return found if isinstance(found, dict) else {}
