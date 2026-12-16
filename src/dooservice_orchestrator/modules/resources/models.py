"""`project_resources` is configured; the usage tables are measured. Neither derives from the other."""

from __future__ import annotations

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import UsageReading


class UsageDailyModel(Model):
    """Keyed on `{environment}:{day}` so each write is an upsert and the day's last beat stands.

    Goes with its environment, project or organization, or by age.
    """

    id = fields.CharField(max_length=64, primary_key=True)
    day = fields.DateField(db_index=True)
    org_id = fields.UUIDField(db_index=True)
    agent_id = fields.UUIDField()
    project_id = fields.UUIDField(db_index=True)
    environment_id = fields.UUIDField(db_index=True)
    environment_name = fields.CharField(max_length=255, default="")

    mode = fields.CharField(max_length=32, default="")
    workers = fields.IntField(default=0)

    db_bytes = fields.BigIntField(default=0)
    filestore_bytes = fields.BigIntField(default=0)
    backup_local_bytes = fields.BigIntField(default=0)
    backup_remote_bytes = fields.BigIntField(default=0)

    requests = fields.IntField(default=0, db_default=0)
    server_errors = fields.IntField(default=0, db_default=0)
    p95_ms = fields.IntField(default=0, db_default=0)
    memory_peak_bytes = fields.BigIntField(default=0, db_default=0)
    cpu_mean = fields.FloatField(default=0, db_default=0)
    restarts = fields.IntField(default=0, db_default=0)
    out_of_memory = fields.IntField(default=0, db_default=0)

    recorded_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "usage_daily"
        indexes = (Index(fields=("project_id", "day")),)


class UsageCurrentModel(Model):
    """One row per environment, keyed on it and replaced on every heartbeat."""

    environment_id = fields.UUIDField(primary_key=True)
    org_id = fields.UUIDField(db_index=True)
    agent_id = fields.UUIDField()
    project_id = fields.UUIDField(db_index=True)
    environment_name = fields.CharField(max_length=255, default="")

    mode = fields.CharField(max_length=32, default="")
    runtime_state = fields.CharField(max_length=32, default="")
    failing = fields.BooleanField(default=False, db_default=False)
    workers = fields.IntField(default=0)

    db_bytes = fields.BigIntField(default=0)
    filestore_bytes = fields.BigIntField(default=0)
    backup_local_bytes = fields.BigIntField(default=0)
    backup_remote_bytes = fields.BigIntField(default=0)

    container_status = fields.CharField(max_length=16, default="", db_default="")
    health = fields.CharField(max_length=16, default="", db_default="")
    restart_count = fields.IntField(default=0, db_default=0)
    oom_killed = fields.BooleanField(default=False, db_default=False)
    memory_bytes = fields.BigIntField(default=0, db_default=0)
    memory_limit_bytes = fields.BigIntField(default=0, db_default=0)
    cpu_percent = fields.FloatField(default=0, db_default=0)
    requests = fields.IntField(default=0, db_default=0)
    server_errors = fields.IntField(default=0, db_default=0)
    p95_ms = fields.IntField(default=0, db_default=0)
    revived = fields.IntField(default=0, db_default=0)

    measured_at = fields.DatetimeField(null=True)
    received_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "usage_current"
        indexes = (Index(fields=("agent_id",)),)

    def to_struct(self) -> UsageReading:
        return UsageReading(
            environment_id=self.environment_id,
            org_id=self.org_id,
            agent_id=self.agent_id,
            project_id=self.project_id,
            environment_name=self.environment_name,
            mode=self.mode,
            runtime_state=self.runtime_state,
            failing=self.failing,
            workers=self.workers,
            db_bytes=self.db_bytes,
            filestore_bytes=self.filestore_bytes,
            backup_local_bytes=self.backup_local_bytes,
            backup_remote_bytes=self.backup_remote_bytes,
            measured_at=self.measured_at,
            received_at=self.received_at,
            container_status=self.container_status,
            health=self.health,
            restart_count=self.restart_count,
            oom_killed=self.oom_killed,
            memory_bytes=self.memory_bytes,
            memory_limit_bytes=self.memory_limit_bytes,
            cpu_percent=self.cpu_percent,
            requests=self.requests,
            server_errors=self.server_errors,
            p95_ms=self.p95_ms,
            revived=self.revived,
        )


class UsageHourlyModel(Model):
    """An environment's load in one hour, folded from each heartbeat as it arrives.

    The proxy counts requests over the last hour, so the hour's last beat holds its own count.
    """

    id = fields.CharField(max_length=64, primary_key=True)
    hour = fields.DatetimeField(db_index=True)
    environment_id = fields.UUIDField(db_index=True)
    project_id = fields.UUIDField(db_index=True)
    org_id = fields.UUIDField(db_index=True)
    samples = fields.IntField(default=0)
    requests = fields.IntField(default=0)
    server_errors = fields.IntField(default=0)
    p95_ms = fields.IntField(default=0)
    memory_sum_bytes = fields.BigIntField(default=0)
    memory_peak_bytes = fields.BigIntField(default=0)
    memory_limit_bytes = fields.BigIntField(default=0)
    cpu_sum = fields.FloatField(default=0)
    cpu_peak = fields.FloatField(default=0)
    restarts = fields.IntField(default=0)
    out_of_memory = fields.IntField(default=0)
    db_bytes = fields.BigIntField(default=0)
    filestore_bytes = fields.BigIntField(default=0)

    class Meta(Model.Meta):
        table = "usage_hourly"


class ContainerRestartModel(Model):
    """A container restarting by itself, as the restart counts of two heartbeats tell it.
    Kept a week: a crash loop is read from the last hour."""

    id = fields.UUIDField(primary_key=True)
    environment_id = fields.UUIDField(db_index=True)
    agent_id = fields.UUIDField()
    restarts = fields.IntField()
    oom_killed = fields.BooleanField(default=False)
    occurred_at = fields.DatetimeField(db_index=True)

    class Meta(Model.Meta):
        table = "container_restarts"


class ProjectResourcesModel(Model):
    """Only production workers are configured: storage is measured and environments are counted.
    `pending_workers` waits for the server's maintenance window."""

    project_id = fields.UUIDField(primary_key=True)
    production_workers = fields.IntField(default=1)
    pending_workers = fields.IntField(null=True)
    updated_by = fields.UUIDField(null=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "project_resources"


class ReservationModel(Model):
    """Room promised to an environment its server has not reported yet; shared by every
    replica, and gone once reported, released or expired."""

    environment_id = fields.UUIDField(primary_key=True)
    agent_pk = fields.UUIDField(db_index=True)
    workers = fields.IntField()
    project_id = fields.UUIDField(null=True, db_index=True)
    expires_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "capacity_reservations"
