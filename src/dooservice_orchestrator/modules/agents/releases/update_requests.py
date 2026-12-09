"""The update job ends when the agent hands off to its updater; the new version shows up
later on the heartbeat. A second request meanwhile would restart the update under way."""

from __future__ import annotations

from datetime import timedelta

from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_protocol.jobs import JobKind

from ..constants import UPDATE_SETTLES_SECONDS
from ..domain import Agent
from ..errors import AgentBusyError, AgentCannotUpdateError, AgentUpdateInProgressError
from .releases import AgentReleases


class UpdateRequests:
    def __init__(self, jobs: JobRepository, releases: AgentReleases) -> None:
        self.jobs = jobs
        self.releases = releases

    @staticmethod
    def ensure_updatable(agent: Agent) -> None:
        """An agent that reports no version has no updater."""
        if not agent.agent_version:
            raise AgentCannotUpdateError(agent.agent_id)

    async def ensure_not_asked(self, agent: Agent) -> None:
        asked = await self.jobs.requested_since(
            agent.id, str(JobKind.AGENT_UPDATE), timedelta(seconds=UPDATE_SETTLES_SECONDS)
        )
        if asked is not None and self.releases.outdated(agent.agent_version):
            raise AgentUpdateInProgressError(agent.agent_id)

    async def ensure_idle(self, agent: Agent) -> None:
        """The update restarts the agent, which ends every job it is running."""
        unfinished = await self.jobs.unfinished_on(agent.id)
        if unfinished:
            raise AgentBusyError(agent.agent_id, [job.kind for job in unfinished])
