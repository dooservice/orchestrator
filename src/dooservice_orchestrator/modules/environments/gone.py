"""Environments a completed deletion removed, as the jobs tell it, for rows kept by a release that did
not forget them or by a module that missed `EnvironmentRemoved`."""

from __future__ import annotations

import uuid

from dooservice_kernel.events import Events

from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_protocol.jobs import JobKind

from .events import EnvironmentsGone


class GoneEnvironments:
    def __init__(self, events: Events) -> None:
        self.events = events

    async def announce(self) -> None:
        deleted = await JobRepository.environments_completed(JobKind.ENV_DELETE)
        gone = frozenset(environment_id for environment_id in deleted if self.is_environment(environment_id))
        if gone:
            await self.events.publish(EnvironmentsGone(gone))

    @staticmethod
    def is_environment(environment_id: str) -> bool:
        try:
            uuid.UUID(environment_id)
        except ValueError:
            return False
        return True
