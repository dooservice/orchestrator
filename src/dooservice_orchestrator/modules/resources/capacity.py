"""Room left on a server, which is a project's only ceiling.

Every Odoo has two sizes. Its ceiling is the container's memory limit, where Docker stops
it so it cannot take its neighbours down. Its guarantee is what it needs at work, and is
what a server promises: the guarantees of what runs and what was just requested must fit in
the memory left after the system and PostgreSQL, and the memory the heartbeat reports free
must cover the newcomer's guarantee. Ceilings may add up to more than the machine, since no
two instances peak together; the server busy alert watches the memory really in use.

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

from .constants import (
    CAPACITY_LOCK,
    MB_PER_GB,
    ODOO_GUARANTEED_SHARE,
    POSTGRES_MEMORY_MAX_GB,
    POSTGRES_MEMORY_SHARE,
    RESERVATION_TTL,
    SYSTEM_MEMORY_MIN_GB,
    SYSTEM_MEMORY_SHARE,
)
from .errors import InsufficientCapacityError, InsufficientFreeMemoryError
from .models import ReservationModel
from .repository import AgentUsageRepository


class OdooMemory:
    """An instance's sizes from the agent's own constants. Zero workers is a threaded Odoo."""

    @staticmethod
    def ceiling_gb(workers: int) -> float:
        """Every worker and the cron at the size Odoo recycles them at, one at the size it kills a
        request at, and the master and the websocket process."""
        if workers <= 0:
            return ODOO_DEVELOPMENT_MB / MB_PER_GB
        megabytes = (
            (workers + 1) * ODOO_PROCESS_SOFT_MB + (ODOO_PROCESS_HARD_MB - ODOO_PROCESS_SOFT_MB) + ODOO_SHARED_MB
        )
        return megabytes / MB_PER_GB

    @staticmethod
    def guaranteed_gb(workers: int) -> float:
        """The master and the websocket process whole, and each worker and the cron at their share."""
        if workers <= 0:
            return ODOO_DEVELOPMENT_MB * ODOO_GUARANTEED_SHARE / MB_PER_GB
        return (ODOO_SHARED_MB + (workers + 1) * ODOO_PROCESS_SOFT_MB * ODOO_GUARANTEED_SHARE) / MB_PER_GB


class Capacity(msgspec.Struct):
    agent_name: str
    memory_total_gb: float
    memory_used_gb: float
    memory_guaranteed_gb: float
    disk_total_gb: float
    disk_used_gb: float
    known: bool = True

    @property
    def memory_free_gb(self) -> float:
        return max(0.0, self.memory_total_gb - self.memory_used_gb)

    @property
    def memory_system_gb(self) -> float:
        return max(self.memory_total_gb * SYSTEM_MEMORY_SHARE, SYSTEM_MEMORY_MIN_GB)

    @property
    def memory_postgres_gb(self) -> float:
        return min(self.memory_total_gb * POSTGRES_MEMORY_SHARE, POSTGRES_MEMORY_MAX_GB)

    @property
    def memory_allocatable_gb(self) -> float:
        """What the environments may be promised."""
        return max(0.0, self.memory_total_gb - self.memory_system_gb - self.memory_postgres_gb)

    @property
    def memory_unpromised_gb(self) -> float:
        return max(0.0, self.memory_allocatable_gb - self.memory_guaranteed_gb)

    @property
    def oversubscribed(self) -> bool:
        return self.memory_guaranteed_gb > self.memory_allocatable_gb

    @property
    def room_gb(self) -> float:
        return min(self.memory_unpromised_gb, self.memory_free_gb)

    @property
    def disk_free_gb(self) -> float:
        return max(0.0, self.disk_total_gb - self.disk_used_gb)

    @property
    def memory_percent(self) -> float:
        if self.memory_total_gb <= 0:
            return 0.0
        return min(100.0, self.memory_used_gb / self.memory_total_gb * 100)

    @staticmethod
    def needed_for(workers: int, replacing: int | None = None) -> float:
        """`replacing` is the instance's current worker count, given back on restart.

        `None` means there is no instance yet, which is not the same as zero workers.
        """
        held = OdooMemory.guaranteed_gb(replacing) if replacing is not None else 0.0
        return max(0.0, OdooMemory.guaranteed_gb(workers) - held)

    def fits(self, workers: int, replacing: int | None = None) -> bool:
        return not self.known or self.needed_for(workers, replacing) <= self.room_gb

    def check(self, workers: int, replacing: int | None = None) -> None:
        """Says which limit stops it: memory already promised, or memory really in use."""
        if self.fits(workers, replacing):
            return
        needed = self.needed_for(workers, replacing)
        if self.memory_unpromised_gb < needed:
            raise InsufficientCapacityError(agent=self.agent_name, needed_gb=needed, free_gb=self.memory_unpromised_gb)
        raise InsufficientFreeMemoryError(agent=self.agent_name, needed_gb=needed, free_gb=self.memory_free_gb)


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
        return Capacity(
            agent_name=agent.name or agent.agent_id,
            memory_total_gb=agent.mem_total_gb or 0.0,
            memory_used_gb=agent.mem_used_gb or 0.0,
            memory_guaranteed_gb=sum(OdooMemory.guaranteed_gb(workers) for workers in running_workers or []),
            disk_total_gb=agent.disk_total_gb or 0.0,
            disk_used_gb=agent.disk_used_gb or 0.0,
            known=reported,
        )
