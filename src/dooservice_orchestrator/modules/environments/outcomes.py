"""Implements jobs' `JobOutcomePort`: what a finished job changed in what is kept of its environment.

Ports are looked up when a result arrives, not at startup: the modules that provide them may
start after this one.
"""

from __future__ import annotations

import logging

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.domain import Job
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort
from dooservice_protocol.jobs import JobKind

from .events import EnvironmentChanged
from .removal import EnvironmentRemoval
from .snapshots import EnvironmentSnapshots

log = logging.getLogger(__name__)


class EnvironmentOutcomes:
    def __init__(self, ports: Ports, events: Events) -> None:
        self.ports = ports
        self.events = events
        self.snapshots = EnvironmentSnapshots()

    async def settled(self, job: Job, result: dict | None) -> None:
        if not job.environment_id:
            return
        project_id = await self.snapshots.project_of(job.environment_id)
        await self.kept(job, result)
        if project_id is not None:
            await self.events.publish(EnvironmentChanged(project_id, job.environment_id))

    async def kept(self, job: Job, result: dict | None) -> None:
        match job.kind:
            case JobKind.ENV_DELETE if result is not None:
                await self.removed(job.environment_id)
            case JobKind.ENV_START | JobKind.ENV_STOP | JobKind.ENV_RESTART | JobKind.ENV_REBUILD if result is not None:
                await self.snapshots.moved(job.environment_id, str(result.get("runtime_state") or ""))
            case JobKind.ENV_PROVISION | JobKind.ENV_CLONE if result is not None:
                await self.snapshots.named(job.environment_id, str(result.get("name") or ""))
            case JobKind.ENV_PROVISION | JobKind.ENV_CLONE:
                await self.snapshots.forget(job.environment_id)

    async def removed(self, environment_id: str) -> None:
        project_id = await self.snapshots.project_of(environment_id)
        if project_id is None:
            log.warning(
                "deleted environment %s belongs to no project known here; only its snapshot goes", environment_id
            )
            await self.snapshots.forget(environment_id)
            return
        removal = EnvironmentRemoval(
            self.ports.get(JobTransport),
            self.ports.get(PlatformDomainsPort),
            self.ports.get(CodeReadingPort),
            self.events,
        )
        await removal.conclude(project_id, environment_id)
