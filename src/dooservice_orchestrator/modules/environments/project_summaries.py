"""Each project's production and last deployment for the project list, asked of its server.

Servers are asked concurrently and answers are cached briefly. A server that does not answer
leaves its projects without a summary instead of delaying the list.
"""

from __future__ import annotations

import asyncio
import logging
import time

from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.projects.domain import ProjectAgent
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort

from .constants import (
    SUMMARY_ASK_TIMEOUT_SECONDS,
    SUMMARY_CONCURRENCY,
    SUMMARY_FAILED_KEPT_SECONDS,
    SUMMARY_KEPT_SECONDS,
)
from .deployments import DeploymentHistory
from .schemas import EnvironmentResponse, ProjectSummaryResponse

log = logging.getLogger(__name__)


class ProjectSummaries:
    """One per application, kept across requests.

    The GitHub integration is looked up per call: the github module publishes it after this one starts.
    """

    def __init__(self, transport: JobTransport, ports: Ports) -> None:
        self.queries = AgentQueries(transport)
        self.ports = ports
        self.kept: dict[str, tuple[float, ProjectSummaryResponse]] = {}
        self.room = asyncio.Semaphore(SUMMARY_CONCURRENCY)

    async def of(self, projects: list[tuple[ProjectAgent, str]]) -> list[ProjectSummaryResponse]:
        return list(await asyncio.gather(*(self.one(mapping, agent_id) for mapping, agent_id in projects)))

    async def one(self, mapping: ProjectAgent, agent_id: str) -> ProjectSummaryResponse:
        """Failures are cached too, so an unresponsive server does not stall every reload."""
        key = str(mapping.project_id)
        kept = self.kept.get(key)
        if kept is not None and time.monotonic() < kept[0]:
            return kept[1]
        async with self.room:
            try:
                summary = await self.ask(mapping, agent_id)
            except Exception:
                log.info("no summary of project %s from %s", mapping.project_name, agent_id, exc_info=True)
                summary = ProjectSummaryResponse(project_id=mapping.project_id)
                self.kept[key] = (time.monotonic() + SUMMARY_FAILED_KEPT_SECONDS, summary)
                return summary
        self.kept[key] = (time.monotonic() + SUMMARY_KEPT_SECONDS, summary)
        return summary

    async def ask(self, mapping: ProjectAgent, agent_id: str) -> ProjectSummaryResponse:
        listed = await self.queries.environments(agent_id, mapping.project_name, timeout=SUMMARY_ASK_TIMEOUT_SECONDS)
        production = listed.production()
        if production is None:
            return ProjectSummaryResponse(project_id=mapping.project_id)
        deployments = await self.queries.deployments(agent_id, str(production.id), timeout=SUMMARY_ASK_TIMEOUT_SECONDS)
        history = DeploymentHistory(self.queries, self.ports.get(GitHubIntegrationPort))
        described = await history.described(mapping.project_id, deployments.deployments[:1])
        return ProjectSummaryResponse(
            project_id=mapping.project_id,
            environment=EnvironmentResponse.of(production),
            deployment=next(iter(described), None),
        )
