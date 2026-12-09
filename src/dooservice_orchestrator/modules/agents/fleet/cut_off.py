"""Fails jobs lost to an agent restart, which will never report.

A job running here, created before the agent's current process and missing from the
heartbeat's running list, is failed. An agent too old to list its jobs is left alone.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

from dooservice_transport.protocol.messages import AgentHeartbeat

from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.api import FailedCreations, JobRepository
from dooservice_orchestrator.modules.jobs.ports import CreationRoom
from dooservice_protocol import AGENT_RESTARTED, FailureCode, JobState

from ..domain import Agent

log = logging.getLogger(__name__)


class CutOffJobs:
    def __init__(self, jobs: JobRepository, domains: PlatformDomainsPort, room: CreationRoom) -> None:
        self.jobs = jobs
        self.failures = FailedCreations(domains, room)

    async def settle(self, agent: Agent, heartbeat: AgentHeartbeat) -> None:
        if heartbeat.running_jobs is None:
            return
        running = set(heartbeat.running_jobs)
        started = datetime.now(UTC) - timedelta(seconds=heartbeat.uptime_seconds)
        for job in await self.jobs.unfinished_on(agent.id):
            if job.status == JobState.RUNNING and str(job.id) not in running and job.created_at < started:
                log.warning("job %s (%s) on %s was cut off by a restart of its agent", job.id, job.kind, agent.agent_id)
                if await self.jobs.fail_if_running(job.id, f"{AGENT_RESTARTED}.", FailureCode.AGENT_RESTARTED):
                    await self.failures.withdraw(job)
