"""Periodic work runs on the leader only, and never twice at once."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from dooservice_kernel.periodic import Periodic
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, ModuleRegistry
from fastapi import FastAPI

from dooservice_orchestrator.database.locking import DatabaseLock

from .constants import PERIODIC_RUN_LOCK
from .domain import EveryReplica
from .leadership import SoleReplica
from .ports import Leadership


class LeaderOnly:
    """A periodic task whose work runs only while this replica leads.

    Each run also holds a database lock named after the task, so a run the old leader is
    still finishing when the leadership changes hands is not overlapped by the new leader's:
    the second waits and then finds the work done. The timer keeps running everywhere; a
    replica that is not leading skips the turn.
    """

    def __init__(self, periodic: Periodic, leadership: Leadership) -> None:
        self.periodic = periodic
        self.leadership = leadership
        self.work: Callable[[], Awaitable[object]] = periodic.work
        self.runs = DatabaseLock(PERIODIC_RUN_LOCK)
        periodic.work = self.when_leading

    @staticmethod
    def around(listener: Listener, leadership: Leadership) -> Listener:
        if isinstance(listener, Periodic) and not isinstance(listener, EveryReplica):
            return LeaderOnly(listener, leadership)
        return listener

    async def when_leading(self) -> object:
        if not self.leadership.leading():
            return None
        async with self.runs.held(self.periodic.name):
            if not self.leadership.leading():
                return None
            return await self.work()

    async def start(self) -> None:
        await self.periodic.start()

    async def stop(self) -> None:
        await self.periodic.stop()


class LeaderGatedRegistry(ModuleRegistry):
    """The modules' listeners, with every periodic task that is not marked `EveryReplica`
    held to the leader. Without the cluster module this process leads alone."""

    def listeners(self, app: FastAPI) -> list[Listener]:
        ports = Ports.of(app)
        leadership = ports.get(Leadership) if ports.has(Leadership) else SoleReplica()
        return [LeaderOnly.around(listener, leadership) for listener in super().listeners(app)]
