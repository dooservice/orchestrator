from __future__ import annotations

import json
import uuid

from dooservice_transport.protocol.update_schedule import UpdateSchedule, UpdateWindow
import msgspec
from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import Agent, AgentOwnership, AgentPlatform, EnrollmentToken, ServerNetwork


class AgentModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    agent_id = fields.CharField(max_length=255, unique=True)
    name = fields.CharField(max_length=255, default="")
    region = fields.CharField(max_length=100, default="")
    registered_at = fields.DatetimeField(auto_now_add=True)
    last_seen = fields.DatetimeField(null=True)
    uptime_seconds = fields.IntField(default=0)
    last_backup_at = fields.DatetimeField(null=True)
    last_backup_ok = fields.BooleanField(null=True)
    backup_failing_since = fields.DatetimeField(null=True)
    infrastructure = fields.TextField(default="", db_default="")
    infrastructure_down_since = fields.DatetimeField(null=True)
    cpu_percent = fields.FloatField(null=True)
    mem_percent = fields.FloatField(null=True)
    mem_used_gb = fields.FloatField(null=True)
    mem_total_gb = fields.FloatField(null=True)
    disk_used_gb = fields.FloatField(null=True)
    disk_total_gb = fields.FloatField(null=True)
    ownership = fields.CharField(max_length=32, default=str(AgentOwnership.UNCLAIMED))
    owner_org_id = fields.UUIDField(null=True)
    server_ip = fields.CharField(max_length=45, default="", db_default="")
    capabilities = fields.CharField(max_length=255, default="", db_default="")
    announced_capabilities = fields.TextField(default="", db_default="")
    sealing_key = fields.CharField(max_length=128, default="", db_default="")
    network = fields.CharField(max_length=16, default="public", db_default="public")
    local_domain = fields.CharField(max_length=255, default="", db_default="")
    agent_version = fields.CharField(max_length=32, default="", db_default="")
    update_failed = fields.CharField(max_length=32, default="", db_default="")
    gitd_installed = fields.BooleanField(default=False, db_default=False)
    gitd_version = fields.CharField(max_length=32, default="", db_default="")
    gitd_pools_bytes = fields.BigIntField(default=0, db_default=0)
    platform = fields.TextField(default="", db_default="")
    early_updates = fields.BooleanField(default=False, db_default=False)
    update_timezone = fields.CharField(max_length=64, default="", db_default="")
    update_automatic = fields.BooleanField(default=True, db_default=True)
    maintenance_start = fields.SmallIntField(default=2, db_default=2)
    maintenance_end = fields.SmallIntField(default=5, db_default=5)
    nats_public_key = fields.CharField(max_length=64, default="", db_default="")
    nats_issued_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "agents"

    def to_struct(self) -> Agent:
        return Agent(
            id=self.id,
            agent_id=self.agent_id,
            name=self.name,
            ownership=AgentOwnership(self.ownership),
            owner_org_id=self.owner_org_id,
            region=self.region,
            server_ip=self.server_ip,
            registered_at=self.registered_at,
            last_seen=self.last_seen,
            uptime_seconds=self.uptime_seconds,
            last_backup_at=self.last_backup_at,
            last_backup_ok=self.last_backup_ok,
            backup_failing_since=self.backup_failing_since,
            infrastructure=json.loads(self.infrastructure) if self.infrastructure else None,
            infrastructure_down_since=self.infrastructure_down_since,
            cpu_percent=self.cpu_percent,
            mem_percent=self.mem_percent,
            mem_used_gb=self.mem_used_gb,
            mem_total_gb=self.mem_total_gb,
            disk_used_gb=self.disk_used_gb,
            disk_total_gb=self.disk_total_gb,
            capabilities=(self.announced_capabilities or self.capabilities).split(),
            sealing_key=self.sealing_key,
            network=ServerNetwork(self.network),
            local_domain=self.local_domain,
            agent_version=self.agent_version,
            update_failed=self.update_failed,
            gitd_installed=self.gitd_installed,
            gitd_version=self.gitd_version,
            gitd_pools_bytes=self.gitd_pools_bytes,
            platform=msgspec.json.decode(self.platform, type=AgentPlatform) if self.platform else AgentPlatform(),
            early_updates=self.early_updates,
            update_schedule=self.update_schedule(),
            nats_public_key=self.nats_public_key,
            nats_issued_at=self.nats_issued_at,
        )

    def update_schedule(self) -> UpdateSchedule:
        return UpdateSchedule(
            timezone=self.update_timezone,
            automatic=self.update_automatic,
            maintenance_window=UpdateWindow(self.maintenance_start, self.maintenance_end),
        )


class AgentEnrollmentTokenModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField()
    token_hash = fields.CharField(max_length=64, unique=True)
    label = fields.CharField(max_length=255, default="")
    timezone = fields.CharField(max_length=64, default="", db_default="")
    created_by = fields.UUIDField()
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField()
    used_at = fields.DatetimeField(null=True)
    agent_pk = fields.UUIDField(null=True)

    class Meta(Model.Meta):
        table = "agent_enrollment_tokens"

    def to_struct(self) -> EnrollmentToken:
        return EnrollmentToken(
            id=self.id,
            org_id=self.org_id,
            label=self.label,
            created_by=self.created_by,
            created_at=self.created_at,
            expires_at=self.expires_at,
            used_at=self.used_at,
            agent_pk=self.agent_pk,
            timezone=self.timezone,
        )


class RetiredAgentIdModel(Model):
    """The id of a server that was removed, and when: not enrolled under again for a while."""

    agent_id = fields.CharField(max_length=255, primary_key=True)
    retired_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "retired_agent_ids"


class AgentMetricModel(Model):
    """A server's load at one moment, written at most every five minutes, kept a month."""

    id = fields.UUIDField(primary_key=True)
    agent_id = fields.UUIDField()
    at = fields.DatetimeField()
    cpu_percent = fields.FloatField(null=True)
    mem_percent = fields.FloatField(null=True)
    mem_used_gb = fields.FloatField(null=True)
    disk_used_gb = fields.FloatField(null=True)

    class Meta(Model.Meta):
        table = "agent_metrics"
        indexes = (Index(fields=("agent_id", "at")),)
