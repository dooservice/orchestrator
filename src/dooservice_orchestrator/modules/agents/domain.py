from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dooservice_transport.protocol.update_schedule import UpdateSchedule
from dooservice_transport.releases import ReleaseManifest
import msgspec

from .constants import (
    AGENT_OFFLINE_AFTER_SECONDS,
    INFRASTRUCTURE_UP,
)

AgentPk = uuid.UUID


class AgentOwnership(StrEnum):
    """Every new agent starts `UNCLAIMED` until enrolled with a token. There is no shared
    pool: projects run only on servers their own organization brought."""

    DEDICATED = "dedicated"
    UNCLAIMED = "unclaimed"


class ServerNetwork(StrEnum):
    """Whether the internet can reach this server. A `private` one still dials out to
    NATS, but its certificates must be issued over DNS. It says nothing about the domain."""

    PUBLIC = "public"
    PRIVATE = "private"


class ComponentReport(msgspec.Struct):
    running: str = ""
    current: bool = True
    healthy: bool = True
    revision: str = ""
    pinned: str = ""


class AgentPlatform(msgspec.Struct):
    """As the last heartbeat reported it. `adopted` is what new things are made from before
    `applied` says the rest caught up; `schedule` is None from agents too old to keep one."""

    applied: str = ""
    target: str = ""
    state: str = ""
    failed_step: str = ""
    blocked_by: str = ""
    components: dict[str, ComponentReport] = msgspec.field(default_factory=dict)
    environments_pending_image: list[str] = msgspec.field(default_factory=list)
    environments_rejecting_image: list[str] = msgspec.field(default_factory=list)
    early: bool = False
    adopted: str = ""
    environment_revisions: dict[str, str] = msgspec.field(default_factory=dict)
    odoo_revisions: dict[str, str] = msgspec.field(default_factory=dict)
    schedule: UpdateSchedule | None = None
    system_timezone: str = ""

    @property
    def failed(self) -> bool:
        return bool(self.failed_step)

    @staticmethod
    def days_since(manifest: ReleaseManifest) -> float | None:
        made = manifest.made_at()
        return None if made is None else (datetime.now(UTC) - made).total_seconds() / 86400


class Agent(msgspec.Struct):
    id: AgentPk
    agent_id: str
    name: str
    ownership: AgentOwnership
    owner_org_id: uuid.UUID | None
    region: str
    server_ip: str
    registered_at: datetime
    last_seen: datetime | None
    uptime_seconds: int
    last_backup_at: datetime | None
    last_backup_ok: bool | None
    cpu_percent: float | None
    mem_percent: float | None
    mem_used_gb: float | None
    mem_total_gb: float | None
    disk_used_gb: float | None
    disk_total_gb: float | None
    capabilities: list[str] = msgspec.field(default_factory=list)
    sealing_key: str = ""
    network: ServerNetwork = ServerNetwork.PUBLIC
    local_domain: str = ""
    agent_version: str = ""
    update_failed: str = ""
    gitd_installed: bool = False
    gitd_version: str = ""
    gitd_pools_bytes: int = 0
    platform: AgentPlatform = msgspec.field(default_factory=AgentPlatform)
    early_updates: bool = False
    update_schedule: UpdateSchedule = msgspec.field(default_factory=UpdateSchedule)
    backup_failing_since: datetime | None = None
    infrastructure: dict[str, str] | None = None
    infrastructure_down_since: datetime | None = None
    nats_public_key: str = ""
    nats_issued_at: datetime | None = None

    @property
    def owns_nats_key(self) -> bool:
        """Without its own key, an agent holds one the orchestrator made and is trusted on
        its JWT alone."""
        return bool(self.nats_public_key)

    @property
    def private(self) -> bool:
        return self.network is ServerNetwork.PRIVATE

    @property
    def domain_suffix(self) -> str:
        """Empty when instances answer under the platform's domain. Independent of `network`."""
        return self.local_domain

    @property
    def online(self) -> bool:
        """Derived from the clock rather than stored, so it is never stale. Offline after
        three missed heartbeats: one is a slow network, three is a machine."""
        if self.last_seen is None:
            return False
        return (self.quiet_seconds or 0) < AGENT_OFFLINE_AFTER_SECONDS

    @property
    def quiet_seconds(self) -> float | None:
        if self.last_seen is None:
            return None
        return (datetime.now(UTC) - self.last_seen).total_seconds()

    @property
    def backup_failing_for(self) -> float | None:
        """Measured from the first failure, not the newest backup: a backup in progress
        reports as not ok, and must not reset the failing stretch."""
        started = self.backup_failing_since or self.last_backup_at
        if started is None:
            return None
        return (datetime.now(UTC) - started).total_seconds()

    @property
    def infrastructure_down(self) -> list[str]:
        """The shared containers that are not up, by name; none from agents too old to say."""
        return sorted(name for name, state in (self.infrastructure or {}).items() if state not in INFRASTRUCTURE_UP)

    @property
    def infrastructure_down_for(self) -> float | None:
        if self.infrastructure_down_since is None:
            return None
        return (datetime.now(UTC) - self.infrastructure_down_since).total_seconds()

    def can(self, capability: str) -> bool:
        """From the last heartbeat rather than the version: what a server can do also
        depends on the credentials its live connection holds."""
        return capability in self.capabilities

    def usable_by(self, org_id: uuid.UUID) -> bool:
        return self.ownership is AgentOwnership.DEDICATED and self.owner_org_id == org_id

    def in_maintenance(self, now: datetime) -> bool:
        """Read in the zone its owner set, else the server's own, else UTC."""
        zone = self.update_schedule.timezone or self.platform.system_timezone or "UTC"
        try:
            local = now.astimezone(ZoneInfo(zone))
        except (ZoneInfoNotFoundError, ValueError):
            local = now.astimezone(UTC)
        return self.update_schedule.maintenance_window.contains(local.hour)


class EnrollmentToken(msgspec.Struct):
    """Stored hashed; the plaintext is shown once, at creation."""

    id: uuid.UUID
    org_id: uuid.UUID
    label: str
    created_by: uuid.UUID
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    agent_pk: AgentPk | None
    timezone: str = ""

    def is_spent(self, now: datetime) -> bool:
        return self.used_at is not None or self.expires_at <= now
