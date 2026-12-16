from __future__ import annotations

import math
from typing import Literal

from dooservice_kernel.http import Schema
from pydantic import Field

from .advice import AdviceReason, WorkerAdvice
from .capacity import Capacity, OdooMemory
from .constants import WORKER_TIERS
from .domain import StorageBreakdown, StorageLine, StorageProject, WorkerChangeTime


class StorageLineResponse(Schema):
    environment: str
    mode: str
    database_gb: float
    filestore_gb: float
    backup_gb: float
    total_gb: float

    @classmethod
    def of(cls, line: StorageLine) -> StorageLineResponse:
        return cls(
            environment=line.environment,
            mode=line.mode,
            database_gb=round(line.database_gb, 2),
            filestore_gb=round(line.filestore_gb, 2),
            backup_gb=round(line.backup_gb, 2),
            total_gb=round(line.total_gb, 2),
        )


class StorageProjectResponse(Schema):
    project_id: str
    project_name: str
    total_gb: float
    environments: list[StorageLineResponse]

    @classmethod
    def of(cls, project: StorageProject) -> StorageProjectResponse:
        return cls(
            project_id=project.project_id,
            project_name=project.project_name,
            total_gb=round(project.total_gb, 2),
            environments=[StorageLineResponse.of(line) for line in project.lines],
        )


class StorageResponse(Schema):
    database_gb: float
    filestore_gb: float
    production_gb: float
    backup_gb: float
    total_gb: float
    projects: list[StorageProjectResponse] = Field(default_factory=list)

    @classmethod
    def of(cls, breakdown: StorageBreakdown) -> StorageResponse:
        return cls(
            database_gb=round(breakdown.database_gb, 2),
            filestore_gb=round(breakdown.filestore_gb, 2),
            production_gb=round(breakdown.production_gb, 2),
            backup_gb=round(breakdown.backup_gb, 2),
            total_gb=round(breakdown.total_gb, 2),
            projects=[StorageProjectResponse.of(project) for project in breakdown.projects],
        )


class WorkerTierResponse(Schema):
    """Costed server-side from the agent's sizing constants, so the browser keeps no second copy.

    `memory_gb` is what the tier is guaranteed and counted against the server; `ceiling_gb` is
    where Docker stops it.
    """

    workers: int
    memory_gb: float
    ceiling_gb: float
    fits: bool

    @classmethod
    def all_for(cls, capacity: Capacity, running: int | None = None) -> list[WorkerTierResponse]:
        """`running` is the project's current tier; one below it fits, but only in the maintenance window."""
        return [
            cls(
                workers=workers,
                memory_gb=OdooMemory.guaranteed_gb(workers),
                ceiling_gb=OdooMemory.ceiling_gb(workers),
                fits=capacity.fits(workers, replacing=running),
            )
            for workers in WORKER_TIERS
        ]


class CapacityResponse(Schema):
    """`known` is false until the server reports once; an empty bar would read as an idle server.

    Memory in use is what the heartbeat reports; guaranteed is what the environments are promised
    out of `memory_allocatable_gb`, the machine less the system and PostgreSQL. `room_gb` is the
    smaller of what is left to promise and what is free.
    """

    agent_name: str
    memory_total_gb: float
    memory_used_gb: float
    memory_free_gb: float
    memory_percent: float
    memory_allocatable_gb: float
    memory_guaranteed_gb: float
    oversubscribed: bool
    room_gb: float
    disk_total_gb: float
    disk_used_gb: float
    disk_free_gb: float
    known: bool
    tiers: list[WorkerTierResponse] = Field(default_factory=list)

    @classmethod
    def of(cls, capacity: Capacity) -> CapacityResponse:
        return cls(
            agent_name=capacity.agent_name,
            memory_total_gb=round(capacity.memory_total_gb, 1),
            memory_used_gb=round(capacity.memory_used_gb, 1),
            memory_free_gb=round(capacity.memory_free_gb, 1),
            memory_percent=round(capacity.memory_percent),
            memory_allocatable_gb=round(capacity.memory_allocatable_gb, 1),
            memory_guaranteed_gb=round(capacity.memory_guaranteed_gb, 1),
            oversubscribed=capacity.oversubscribed,
            room_gb=math.floor(capacity.room_gb * 10) / 10,
            disk_total_gb=round(capacity.disk_total_gb, 1),
            disk_used_gb=round(capacity.disk_used_gb, 1),
            disk_free_gb=round(capacity.disk_free_gb, 1),
            known=capacity.known,
            tiers=WorkerTierResponse.all_for(capacity),
        )


class WorkerAdviceResponse(Schema):
    """`suggested` equals `current` when nothing should change; `fits` says whether the machine holds it."""

    current: int
    suggested: int
    reason: AdviceReason
    figures: dict[str, int] = Field(default_factory=dict)
    fits: bool = True

    @classmethod
    def of(cls, advice: WorkerAdvice, capacity: Capacity) -> WorkerAdviceResponse:
        return cls(
            current=advice.current,
            suggested=advice.suggested,
            reason=advice.reason,
            figures=advice.figures,
            fits=capacity.fits(advice.suggested, replacing=advice.current),
        )


class ProjectResourcesResponse(Schema):
    """`pending_workers` is a change left for the server's maintenance window."""

    project_id: str
    production_workers: int
    memory_gb: float
    storage_gb: float
    capacity: CapacityResponse
    advice: WorkerAdviceResponse
    pending_workers: int | None = None
    tiers: list[WorkerTierResponse] = Field(default_factory=list)


class HistoryPointResponse(Schema):
    """Bytes rather than rounded gigabytes, so slow growth still shows on a chart."""

    day: str
    environment: str
    mode: str
    database_bytes: int
    filestore_bytes: int
    backup_bytes: int


class UsageHistoryResponse(Schema):
    """Oldest first."""

    days: int
    points: list[HistoryPointResponse] = Field(default_factory=list)

    @classmethod
    def of(cls, rows, days: int) -> UsageHistoryResponse:
        return cls(
            days=days,
            points=[
                HistoryPointResponse(
                    day=row.day.isoformat(),
                    environment=row.environment_name,
                    mode=row.mode,
                    database_bytes=row.db_bytes,
                    filestore_bytes=row.filestore_bytes,
                    backup_bytes=row.backup_local_bytes + row.backup_remote_bytes,
                )
                for row in rows
            ],
        )


class HealthTableResponse(Schema):
    name: str
    bytes: int
    rows: int


class HealthFindingResponse(Schema):
    code: str
    table: str
    count: int


class SlowStatementResponse(Schema):
    """One of the statements that took the database's time: in total, per call, and how often."""

    total_ms: int
    calls: int
    mean_ms: float
    rows: int
    query: str


class ScannedTableResponse(Schema):
    """A large table read whole more often than through an index."""

    name: str
    seq_scans: int
    index_scans: int
    rows: int


class DatabaseHealthResponse(Schema):
    """`reachable` false is an answer, not an error.

    It can come with a real `total_bytes`: the size is asked of the cluster and the tables of the
    database, so the second can fail while the first stands.
    """

    database: str
    reachable: bool
    total_bytes: int = 0
    tables: list[HealthTableResponse] = Field(default_factory=list)
    findings: list[HealthFindingResponse] = Field(default_factory=list)
    error: str = ""
    slow_statements: list[SlowStatementResponse] = Field(default_factory=list)
    scanned_tables: list[ScannedTableResponse] = Field(default_factory=list)
    statements_error: str = ""


class UpdateWorkersRequest(Schema):
    """The total, not a delta, so screens need not agree on a base. Fewer workers only `maintenance`."""

    production_workers: int
    when: WorkerChangeTime = WorkerChangeTime.NOW


LoadPeriod = Literal["day", "week", "month", "year"]


class LoadPointResponse(Schema):
    """An hour, or a day on the year's chart. Requests and failures are counts in it; the p95 is a
    day's slowest hour; CPU is of one core, 100 being one core busy."""

    at: str
    requests: int
    server_errors: int
    p95_ms: int
    memory_peak_bytes: int
    cpu_mean: float
    restarts: int
    out_of_memory: int
    database_bytes: int
    filestore_bytes: int


class LoadResponse(Schema):
    """Oldest first; `memory_limit_bytes` is the container's ceiling now."""

    period: LoadPeriod
    memory_limit_bytes: int
    points: list[LoadPointResponse] = Field(default_factory=list)
