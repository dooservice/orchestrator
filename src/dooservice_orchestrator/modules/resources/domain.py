from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec


class HeldReading(msgspec.Struct, frozen=True):
    project_id: uuid.UUID
    restart_count: int


class StorageLine(msgspec.Struct):
    """Carries its own name: a project can run several development environments."""

    project_id: str
    project_name: str
    environment: str
    mode: str
    database_gb: float
    filestore_gb: float
    backup_gb: float

    @property
    def total_gb(self) -> float:
        return self.database_gb + self.filestore_gb + self.backup_gb


class StorageProject(msgspec.Struct):
    project_id: str
    project_name: str
    lines: list[StorageLine]

    @property
    def total_gb(self) -> float:
        return sum(line.total_gb for line in self.lines)


class StorageBreakdown(msgspec.Struct):
    """Shaped like the bill: every number can be checked on the customer's own instance."""

    database_gb: float
    filestore_gb: float
    backup_gb: float
    projects: list[StorageProject] = msgspec.field(default_factory=list)

    @property
    def production_gb(self) -> float:
        """The database and its attachments: what customers mean by the size of their instance."""
        return self.database_gb + self.filestore_gb

    @property
    def total_gb(self) -> float:
        return self.production_gb + self.backup_gb


class UsageReading(msgspec.Struct, frozen=True):
    """An environment's last reported usage, as other modules read it."""

    environment_id: uuid.UUID
    org_id: uuid.UUID
    agent_id: uuid.UUID
    project_id: uuid.UUID
    environment_name: str
    mode: str
    runtime_state: str
    failing: bool
    workers: int
    db_bytes: int
    filestore_bytes: int
    backup_local_bytes: int
    backup_remote_bytes: int
    measured_at: datetime | None
    received_at: datetime
    container_status: str = ""
    health: str = ""
    restart_count: int = 0
    oom_killed: bool = False
    memory_bytes: int = 0
    memory_limit_bytes: int = 0
    cpu_percent: float = 0.0
    requests: int = 0
    server_errors: int = 0
    p95_ms: int = 0
    revived: int = 0


class LoadSummary(msgspec.Struct, frozen=True):
    """An environment's days added up: requests and failures summed, the slowest day's p95, the memory
    peak, the mean CPU of one core, and how much its database and files grew from the first day to the last."""

    environment_id: uuid.UUID
    days: int
    requests: int
    server_errors: int
    p95_ms: int
    memory_peak_bytes: int
    cpu_mean: float
    restarts: int
    out_of_memory: int
    database_bytes: int
    database_growth_bytes: int
    filestore_bytes: int
    filestore_growth_bytes: int


class WorkerChangeTime(StrEnum):
    """`now` restarts Odoo at once; `maintenance` waits for the server's maintenance window."""

    NOW = "now"
    MAINTENANCE = "maintenance"
