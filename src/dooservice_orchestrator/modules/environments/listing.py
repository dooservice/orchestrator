"""A project's environments: asked to its server when it answers, otherwise as last known.

The page must open with the server off or slow, so a failed or late answer falls back to what
is kept, marked `stale` with the moment it was last known. `live` insists on the server's answer
and lets its failure through.
"""

from __future__ import annotations

from datetime import UTC, datetime
import logging
import uuid

import msgspec

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import AgentUsageRepository, UsageRepository
from dooservice_orchestrator.modules.resources.domain import UsageReading
from dooservice_protocol import ListedEnvironment

from .constants import AGENT_UNREACHABLE, LIVE_LISTING_TIMEOUT_SECONDS, LOAD_RESTARTS_WINDOW
from .schemas import EnvironmentListResponse, EnvironmentLoadResponse, EnvironmentResponse
from .snapshots import EnvironmentSnapshotModel, EnvironmentSnapshots
from .temporary import TemporaryCopies

log = logging.getLogger(__name__)


class KeptEnvironments:
    """Each kept environment with the heartbeat's reading laid over it when that is newer.

    One the server stopped reporting in a later heartbeat is gone; one still being created, with
    no name yet, is not shown.
    """

    def __init__(self, snapshots: list[EnvironmentSnapshotModel], readings: list[UsageReading]) -> None:
        self.snapshots = snapshots
        self.readings = {reading.environment_id: reading for reading in readings}
        self.last_reading = max((reading.received_at for reading in readings), default=None)
        self.moments: list[datetime] = []

    def environments(self) -> list[ListedEnvironment]:
        served: list[ListedEnvironment] = []
        unread = dict(self.readings)
        for snapshot in self.snapshots:
            reading = unread.pop(snapshot.environment_id, None)
            if reading is None and self.last_reading is not None and self.last_reading > snapshot.refreshed_at:
                continue
            if reading is None and not snapshot.name:
                continue
            environment = dict(snapshot.listing) or self.bare(snapshot, snapshot.refreshed_at)
            moment = snapshot.refreshed_at
            if reading is not None and reading.received_at > snapshot.refreshed_at:
                environment.update(self.read(reading, environment))
                moment = reading.received_at
            self.serve(served, environment, moment)
        for reading in unread.values():
            self.serve(served, self.bare(reading, reading.received_at), reading.received_at)
        return EnvironmentListing.ordered(served)

    def serve(self, served: list[ListedEnvironment], environment: dict, moment: datetime) -> None:
        """One kept without a valid mode or state is left out rather than failing the page."""
        try:
            served.append(msgspec.convert(environment, ListedEnvironment))
        except msgspec.ValidationError:
            return
        self.moments.append(moment)

    def refreshed_at(self) -> datetime | None:
        return max(self.moments, default=None)

    @staticmethod
    def read(reading: UsageReading, environment: dict) -> dict:
        return {
            "name": reading.environment_name or environment.get("name", ""),
            "mode": reading.mode or environment.get("mode", ""),
            "runtime_state": reading.runtime_state or environment.get("runtime_state", ""),
        }

    @staticmethod
    def bare(row: EnvironmentSnapshotModel | UsageReading, moment: datetime) -> dict:
        """The environment's full shape from what a heartbeat says of it, for one never listed here."""
        name = row.name if isinstance(row, EnvironmentSnapshotModel) else row.environment_name
        return {
            "id": str(row.environment_id),
            "name": name,
            "project_id": str(row.project_id),
            "mode": row.mode,
            "runtime_state": row.runtime_state,
            "created_at": moment.isoformat(),
            "updated_at": moment.isoformat(),
        }


class EnvironmentListing:
    def __init__(self, queries: AgentQueries, agents: AgentRepository, snapshots: EnvironmentSnapshots) -> None:
        self.queries = queries
        self.agents = agents
        self.snapshots = snapshots

    @staticmethod
    def ordered(environments: list[ListedEnvironment]) -> list[ListedEnvironment]:
        return sorted(environments, key=lambda each: (not each.production, each.name))

    async def of(self, access: ProjectAccess, live: bool = False) -> EnvironmentListResponse:
        """Each with when it deletes itself, if it is a temporary copy."""
        listed = await self.listing(access, live)
        temporary = await TemporaryCopies().of_project(access.project_id)
        loads = await self.loads(access)
        for environment in listed.environments:
            environment.temporary_until = temporary.get(str(environment.id))
            environment.load = loads.get(environment.id)
        return listed

    @staticmethod
    async def loads(access: ProjectAccess) -> dict[uuid.UUID, EnvironmentLoadResponse]:
        """From each environment's last heartbeat reading; none from agents too old to say."""
        readings = await UsageRepository().current_for_project(access.project_id)
        since = datetime.now(UTC) - LOAD_RESTARTS_WINDOW
        restarts = await AgentUsageRepository().restarts_since(access.agent_pk, since)
        return {
            reading.environment_id: EnvironmentLoadResponse(
                container_status=reading.container_status,
                health=reading.health,
                memory_bytes=reading.memory_bytes,
                memory_limit_bytes=reading.memory_limit_bytes,
                cpu_percent=reading.cpu_percent,
                restarts=restarts.get(reading.environment_id, (0, False))[0] + reading.revived,
                oom_killed=reading.oom_killed,
                requests=reading.requests,
                server_errors=reading.server_errors,
                p95_ms=reading.p95_ms,
                measured_at=reading.received_at,
            )
            for reading in readings
            if reading.container_status
        }

    async def listing(self, access: ProjectAccess, live: bool) -> EnvironmentListResponse:
        if live:
            return await self.asked(access, timeout=None)
        online = (await self.agents.get(access.agent_pk)).online
        if online:
            try:
                return await self.asked(access, timeout=LIVE_LISTING_TIMEOUT_SECONDS)
            except AGENT_UNREACHABLE:
                log.warning(
                    "the server of project %s did not list its environments; serving the kept ones", access.project_id
                )
        return await self.kept(access, online)

    async def asked(self, access: ProjectAccess, timeout: int | None) -> EnvironmentListResponse:
        name = access.mapping.project_name
        if timeout is None:
            reply = await self.queries.environments(access.agent_id, name, access.project_id)
        else:
            reply = await self.queries.environments(access.agent_id, name, access.project_id, timeout)
        await self.snapshots.replace(access.project_id, access.agent_pk, reply.environments)
        return EnvironmentListResponse(
            environments=[EnvironmentResponse.of(each) for each in self.ordered(reply.environments)],
            stale=False,
            refreshed_at=datetime.now(UTC),
            agent_online=True,
        )

    async def kept(self, access: ProjectAccess, online: bool) -> EnvironmentListResponse:
        kept = KeptEnvironments(
            await self.snapshots.of_project(access.project_id),
            await UsageRepository().current_for_project(access.project_id),
        )
        return EnvironmentListResponse(
            environments=[EnvironmentResponse.of(each) for each in kept.environments()],
            stale=True,
            refreshed_at=kept.refreshed_at(),
            agent_online=online,
        )
