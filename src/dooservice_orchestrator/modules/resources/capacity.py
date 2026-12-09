"""Room left on a server, which is a project's only ceiling.

Room is the smaller of memory not yet promised to containers (each Odoo has a memory limit,
and one over the line fails to start rather than queue) and memory the heartbeat reports free
(which also sees Postgres, Docker and the kernel). Sizes use the agent's own constants.
A requested environment is reserved at once, until the server reports it or the reservation
expires, and released as soon as the environment or project is deleted or creation fails.
Reservations are rows, so every replica counts them.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

import msgspec
from tortoise.expressions import Q

from dooservice_models.constants import (
    ODOO_DEVELOPMENT_MB,
    ODOO_PROCESS_HARD_MB,
    ODOO_PROCESS_SOFT_MB,
    ODOO_SHARED_MB,
)
from dooservice_orchestrator.database.locking import DatabaseLock
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.domain import Agent, AgentPk

from .constants import CAPACITY_LOCK, MB_PER_GB, POSTGRES_MEMORY_MAX_GB, POSTGRES_MEMORY_SHARE, RESERVATION_TTL
from .errors import InsufficientCapacityError
from .models import ReservationModel
from .repository import AgentUsageRepository


class Capacity(msgspec.Struct):
    agent_name: str
    memory_total_gb: float
    memory_used_gb: float
    memory_committed_gb: float
    disk_total_gb: float
    disk_used_gb: float
    known: bool = True

    @property
    def memory_free_gb(self) -> float:
        return max(0.0, self.memory_total_gb - self.memory_used_gb)

    @property
    def memory_uncommitted_gb(self) -> float:
        """Negative before the clamp on an oversubscribed machine."""
        return max(0.0, self.memory_total_gb - self.memory_committed_gb)

    @property
    def oversubscribed(self) -> bool:
        return self.memory_committed_gb > self.memory_total_gb

    @property
    def room_gb(self) -> float:
        return min(self.memory_free_gb, self.memory_uncommitted_gb)

    @property
    def disk_free_gb(self) -> float:
        return max(0.0, self.disk_total_gb - self.disk_used_gb)

    @property
    def memory_percent(self) -> float:
        if self.memory_total_gb <= 0:
            return 0.0
        return min(100.0, self.memory_used_gb / self.memory_total_gb * 100)

    @staticmethod
    def memory_for(workers: int) -> float:
        """The agent's own sizing of the container, or this would promise room the machine refuses:
        every worker and the cron at the size Odoo recycles them at, one at the size it kills a
        request at, and the master and the websocket process. Zero workers is a threaded Odoo."""
        if workers <= 0:
            return ODOO_DEVELOPMENT_MB / MB_PER_GB
        megabytes = (
            (workers + 1) * ODOO_PROCESS_SOFT_MB + (ODOO_PROCESS_HARD_MB - ODOO_PROCESS_SOFT_MB) + ODOO_SHARED_MB
        )
        return megabytes / MB_PER_GB

    @staticmethod
    def memory_for_postgres(total_gb: float) -> float:
        """PostgreSQL's own cache, which the agent sizes at a quarter of the machine: promised
        before any instance, so the server never counts it as room."""
        return min(total_gb * POSTGRES_MEMORY_SHARE, POSTGRES_MEMORY_MAX_GB)

    def needed_for(self, workers: int, replacing: int | None = None) -> float:
        """`replacing` is the instance's current worker count, given back on restart.

        `None` means there is no instance yet, which is not the same as zero workers.
        """
        held = self.memory_for(replacing) if replacing is not None else 0.0
        return max(0.0, self.memory_for(workers) - held)

    def fits(self, workers: int, replacing: int | None = None) -> bool:
        if not self.known:
            return True
        return self.needed_for(workers, replacing) <= self.room_gb

    def check(self, workers: int, replacing: int | None = None) -> None:
        if not self.fits(workers, replacing):
            raise InsufficientCapacityError(
                agent=self.agent_name,
                needed_gb=self.needed_for(workers, replacing),
                free_gb=self.room_gb,
            )


class Reservations:
    """Kept in the database, so every replica sees the room another one promised. It only
    bridges the gap until the next heartbeat; the lock orders the check and the hold of one
    server's room across replicas.
    """

    def __init__(self) -> None:
        self.lock = DatabaseLock(CAPACITY_LOCK)

    async def hold(
        self, agent_pk: AgentPk, environment_id: uuid.UUID, workers: int, project_id: uuid.UUID | None = None
    ) -> None:
        await ReservationModel.update_or_create(
            {
                "agent_pk": agent_pk,
                "workers": workers,
                "project_id": project_id,
                "expires_at": datetime.now(UTC) + RESERVATION_TTL,
            },
            environment_id=environment_id,
        )

    async def release(self, agent_pk: AgentPk, environment_id: uuid.UUID) -> None:
        await ReservationModel.filter(agent_pk=agent_pk, environment_id=environment_id).delete()

    async def belongs(self, environment_id: uuid.UUID, project_id: uuid.UUID) -> None:
        """A project's first reservation is made before the project exists."""
        await ReservationModel.filter(environment_id=environment_id).update(project_id=project_id)

    async def forget(self, environment_id: uuid.UUID) -> None:
        await ReservationModel.filter(environment_id=environment_id).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await ReservationModel.filter(project_id=project_id).delete()

    async def pending(self, agent_pk: AgentPk, reported: set[uuid.UUID]) -> list[int]:
        """Reserved workers neither reported by the server nor expired."""
        held = ReservationModel.filter(agent_pk=agent_pk)
        await held.filter(Q(environment_id__in=reported) | Q(expires_at__lte=datetime.now(UTC))).delete()
        return [reservation.workers for reservation in await ReservationModel.filter(agent_pk=agent_pk)]


class AgentCapacity:
    def __init__(
        self,
        agents: AgentRepository | None = None,
        usage: AgentUsageRepository | None = None,
        reservations: Reservations | None = None,
    ) -> None:
        self.agents = agents or AgentRepository()
        self.usage = usage or AgentUsageRepository()
        self.reservations = reservations or Reservations()

    async def of(self, agent_pk: AgentPk) -> Capacity:
        agent = await self.agents.get(agent_pk)
        running = await self.usage.running_workers(agent_pk)
        pending = await self.reservations.pending(agent_pk, await self.usage.reported_environments(agent_pk))
        return self.describe(agent, running + pending)

    async def claim(
        self, agent_pk: AgentPk, environment_id: uuid.UUID, workers: int, project_id: uuid.UUID | None = None
    ) -> None:
        """Checks the fit and reserves under one lock, so two requests cannot both pass against the same
        free memory.
        """
        async with self.reservations.lock.held(str(agent_pk)):
            (await self.of(agent_pk)).check(workers)
            await self.reservations.hold(agent_pk, environment_id, workers, project_id)

    async def release(self, agent_pk: AgentPk, environment_id: uuid.UUID) -> None:
        await self.reservations.release(agent_pk, environment_id)

    async def forget(self, environment_id: str) -> None:
        """A name that is not an environment id was never reserved."""
        try:
            reserved = uuid.UUID(environment_id)
        except ValueError:
            return
        await self.reservations.forget(reserved)

    @staticmethod
    def describe(agent: Agent, running_workers: list[int] | None = None) -> Capacity:
        """A server that never reported is `known=False`; zero would read as a full machine."""
        reported = agent.mem_total_gb is not None and agent.disk_total_gb is not None
        committed = sum(Capacity.memory_for(workers) for workers in running_workers or [])
        committed += Capacity.memory_for_postgres(agent.mem_total_gb or 0.0)
        return Capacity(
            agent_name=agent.name or agent.agent_id,
            memory_total_gb=agent.mem_total_gb or 0.0,
            memory_used_gb=agent.mem_used_gb or 0.0,
            memory_committed_gb=committed,
            disk_total_gb=agent.disk_total_gb or 0.0,
            disk_used_gb=agent.disk_used_gb or 0.0,
            known=reported,
        )
