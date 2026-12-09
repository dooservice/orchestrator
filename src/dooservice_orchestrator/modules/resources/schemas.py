from __future__ import annotations

import math

from dooservice_kernel.http import Schema
from pydantic import Field

from .capacity import Capacity
from .domain import StorageBreakdown, StorageLine, StorageProject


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


class CapacityResponse(Schema):
    """`known` is false until the server reports once; an empty bar would read as an idle server."""

    agent_name: str
    memory_total_gb: float
    memory_used_gb: float
    memory_free_gb: float
    memory_percent: float
    memory_committed_gb: float
    oversubscribed: bool
    room_gb: float
    disk_total_gb: float
    disk_used_gb: float
    disk_free_gb: float
    known: bool

    @classmethod
    def of(cls, capacity: Capacity) -> CapacityResponse:
        return cls(
            agent_name=capacity.agent_name,
            memory_total_gb=round(capacity.memory_total_gb, 1),
            memory_used_gb=round(capacity.memory_used_gb, 1),
            memory_free_gb=round(capacity.memory_free_gb, 1),
            memory_percent=round(capacity.memory_percent),
            memory_committed_gb=round(capacity.memory_committed_gb, 1),
            oversubscribed=capacity.oversubscribed,
            room_gb=math.floor(capacity.room_gb * 10) / 10,
            disk_total_gb=round(capacity.disk_total_gb, 1),
            disk_used_gb=round(capacity.disk_used_gb, 1),
            disk_free_gb=round(capacity.disk_free_gb, 1),
            known=capacity.known,
        )


class WorkerTierResponse(Schema):
    """Costed server-side from the agent's sizing constants, so the browser keeps no second copy."""

    workers: int
    memory_gb: float
    fits: bool


class ProjectResourcesResponse(Schema):
    project_id: str
    production_workers: int
    memory_gb: float
    storage_gb: float
    capacity: CapacityResponse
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


class OrgProjectResponse(Schema):
    id: str
    name: str
    environments: int


class UsageSummaryResponse(Schema):
    """Counted per project: one production Odoo and its development environments."""

    projects: list[OrgProjectResponse] = Field(default_factory=list)
    environments: int = 0
    servers: int = 0

    @classmethod
    def of(cls, projects: list[OrgProjectResponse], environments: int, servers: int) -> UsageSummaryResponse:
        return cls(projects=projects, environments=environments, servers=servers)


class UpdateWorkersRequest(Schema):
    """The total, not a delta, so screens need not agree on a base."""

    production_workers: int
