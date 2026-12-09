from __future__ import annotations

import uuid

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import JobState

from .events import JobChanged
from .ports import AgentVersionGate
from .repository import JobRepository


class JobDispatcher:
    """The single path for sending a job to an agent."""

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
        job_id = await self.transport.dispatch_to_agent(agent_id, kind, args)
        await self.jobs.record(uuid.UUID(job_id), agent_pk, user_id, kind, environment_id, commit)
        if self.events is not None:
            await self.events.publish(JobChanged(uuid.UUID(job_id), agent_pk, str(JobState.QUEUED), environment_id))
        return uuid.UUID(job_id)
