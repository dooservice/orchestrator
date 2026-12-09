"""A provision or clone publishes its environment's name before the job starts, so the
certificate is issued at the first attempt. When it fails the environment never exists:
the name is withdrawn and the memory reserved for it released.
"""

from __future__ import annotations

import logging

from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort

from .constants import CREATES_ENVIRONMENT
from .domain import Job
from .ports import CreationRoom

log = logging.getLogger(__name__)


class FailedCreations:
    def __init__(self, domains: PlatformDomainsPort | None, room: CreationRoom) -> None:
        self.domains = domains
        self.room = room

    async def withdraw(self, job: Job) -> None:
        if job.kind not in CREATES_ENVIRONMENT or not job.environment_id:
            return
        await self.room.forget(job.environment_id)
        if self.domains is None:
            return
        try:
            withdrawn = await self.domains.retract(HostnameOwner.ENVIRONMENT, job.environment_id)
        except Exception:
            log.exception("could not withdraw the name of %s after its %s failed", job.environment_id, job.kind)
            return
        if withdrawn:
            log.info("withdrew %s: its %s failed", withdrawn, job.kind)
