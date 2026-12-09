from __future__ import annotations

import logging

from dooservice_orchestrator.modules.agents.events import AgentDeleted
from dooservice_orchestrator.modules.bus.ports import JobTransport

from .constants import REMOVED_SERVER_ERROR
from .domain import JobFailureCode
from .repository import JobRepository

log = logging.getLogger(__name__)


class RemovedServer:
    def __init__(self, transport: JobTransport, jobs: JobRepository) -> None:
        self.transport = transport
        self.jobs = jobs

    async def clear(self, event: AgentDeleted) -> None:
        for job in await self.jobs.unfinished_on(event.agent_pk):
            await self.jobs.set_failed(job.id, REMOVED_SERVER_ERROR, JobFailureCode.SERVER_REMOVED)
        try:
            await self.transport.forget_agent(event.agent_id)
        except Exception:
            log.warning("could not remove the queue of %s; a new install waits for it", event.agent_id, exc_info=True)
