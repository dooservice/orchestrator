"""A backup of every production environment now, as the panel asks for one.

One at a time, each awaited, so a server never runs many dumps at once. Offline servers
are skipped and a job nobody picks up is given up on, so one server cannot hold up the rest.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import JobState
from dooservice_protocol.jobs import JobKind

from ..constants import BACKUP_WAIT_SECONDS, DESCRIPTION, JOB_FINISHED_STATES, POLL_SECONDS, QUEUED_GIVE_UP_SECONDS
from ..domain import FleetBackup

log = logging.getLogger(__name__)


class FleetBackups:
    def __init__(self, dispatcher: JobDispatcher, agents: AgentRepository, poll_seconds: float = POLL_SECONDS) -> None:
        self.dispatcher = dispatcher
        self.agents = agents
        self.poll_seconds = poll_seconds

    async def run(self, dry_run: bool = True, environment_id: str = "", report=print) -> FleetBackup:
        outcome = FleetBackup(dry_run=dry_run)
        agents = {agent.id: agent for agent in await self.agents.list_all()}
        for row in await UsageRepository.production_readings(environment_id=environment_id):
            label = f"{row.environment_name} ({row.environment_id})"
            agent = agents.get(row.agent_id)
            if agent is None:
                outcome.failed[label] = "its server is not registered"
            elif not agent.online:
                outcome.failed[label] = "its server is offline"
            elif dry_run:
                outcome.done.append(label)
            else:
                report(f"  {label}: backing up…")
                problem = await self.back_up(agent.id, agent.agent_id, str(row.environment_id))
                if problem:
                    outcome.failed[label] = problem
                else:
                    outcome.done.append(label)
                report(f"  {label}: {problem or 'done'}")
        log.info("Fleet backup: %s", outcome.summary())
        return outcome

    async def back_up(self, agent_pk: uuid.UUID, agent_id: str, environment_id: str) -> str:
        """Empty when the backup is in, otherwise why it is not."""
        try:
            job_id = await self.dispatcher.dispatch(
                agent_pk,
                agent_id,
                str(JobKind.BACKUP_CREATE),
                {"environment_id": environment_id, "backup_type": "full", "description": DESCRIPTION},
                None,
                environment_id,
            )
        except Exception as error:
            return f"could not be asked: {error or type(error).__name__}"
        return await self.outcome_of(job_id)

    async def outcome_of(self, job_id: uuid.UUID) -> str:
        started = time.monotonic()
        while time.monotonic() < started + BACKUP_WAIT_SECONDS:
            job = await JobRepository().find(job_id)
            if job is not None and job.status in JOB_FINISHED_STATES:
                return "" if job.status == JobState.COMPLETED else (job.error or "failed")[:300]
            never_started = job is None or job.status == str(JobState.QUEUED)
            if never_started and time.monotonic() > started + QUEUED_GIVE_UP_SECONDS:
                return f"its server never picked it up; see job {job_id}"
            await asyncio.sleep(self.poll_seconds)
        return f"still running after {BACKUP_WAIT_SECONDS // 60} minutes; see job {job_id}"
