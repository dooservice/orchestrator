from __future__ import annotations

import logging
import uuid

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.database.locking import DatabaseLock
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import JobState

from .constants import COMMIT_DISPATCH_LOCK
from .events import JobChanged
from .ports import AgentVersionGate
from .repository import JobRepository

log = logging.getLogger(__name__)


class JobDispatcher:
    """The single path for sending a job to an agent.

    A commit still queued or running on an environment is not sent to it again: the answer
    is the job already on its way, whoever asked first.
    """

    def __init__(
        self, transport: JobTransport, jobs: JobRepository, releases: AgentVersionGate, events: Events | None = None
    ) -> None:
        self.transport = transport
        self.jobs = jobs
        self.releases = releases
        self.events = events

    @classmethod
    def of(cls, app: FastAPI) -> JobDispatcher:
        ports = Ports.of(app)
        return cls(ports.get(JobTransport), JobRepository(), ports.get(AgentVersionGate), ports.get(Events))

    async def dispatch(
        self,
        agent_pk: uuid.UUID,
        agent_id: str,
        kind: str,
        args: dict,
        user_id: uuid.UUID | None,
        environment_id: str = "",
        commit: str = "",
    ) -> uuid.UUID:
        await self.releases.ensure_supported(agent_pk, agent_id, kind)
        if not (commit and environment_id):
            return await self.send(agent_pk, agent_id, kind, args, user_id, environment_id, commit)
        async with DatabaseLock(COMMIT_DISPATCH_LOCK).held(environment_id):
            on_its_way = await self.jobs.unfinished_for(environment_id, kind, commit)
            if on_its_way is not None:
                log.info("%s of %s to env %s is already job %s", kind, commit, environment_id, on_its_way.id)
                return on_its_way.id
            return await self.send(agent_pk, agent_id, kind, args, user_id, environment_id, commit)

    async def send(
        self,
        agent_pk: uuid.UUID,
        agent_id: str,
        kind: str,
        args: dict,
        user_id: uuid.UUID | None,
        environment_id: str,
        commit: str,
    ) -> uuid.UUID:
        job_id = uuid.UUID(await self.transport.dispatch_to_agent(agent_id, kind, args))
        await self.jobs.record(job_id, agent_pk, user_id, kind, environment_id, commit)
        if self.events is not None:
            await self.events.publish(JobChanged(job_id, agent_pk, str(JobState.QUEUED), environment_id))
        return job_id
