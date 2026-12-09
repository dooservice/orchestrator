from __future__ import annotations

from datetime import datetime
from typing import Literal
import uuid

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import (
    DnsLabel,
    Label,
    Secret,
    TextLine,
    TimeZoneName,
)
from dooservice_transport.releases import ReleaseManifest
import msgspec
from pydantic import Field

from dooservice_models import TlsMode
from dooservice_orchestrator.modules.nats_identity.api import NatsUserKey
from dooservice_protocol import AgentCapability

from .domain import Agent, AgentOwnership, EnrollmentToken
from .releases.platform_schemas import AgentPlatformResponse, UpdateScheduleSchema
from .releases.releases import AgentReleases
from .releases.server_update import ServerUpdate, UpdateState


class AgentResponse(Schema):
    id: uuid.UUID
    agent_id: str
    name: str
    ownership: AgentOwnership
    owner_org_id: uuid.UUID | None
    region: str
    server_ip: str
    online: bool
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
    capabilities: list[str] = Field(default_factory=list)
    network: str = "public"
    local_domain: str = ""
    agent_version: str = ""
    update_failed: str = ""
    gitd_installed: bool = False
    gitd_version: str = ""
    gitd_pools_bytes: int = 0
    platform: AgentPlatformResponse = Field(default_factory=AgentPlatformResponse)
    early_updates: bool = False
    update_schedule: UpdateScheduleSchema = Field(default_factory=UpdateScheduleSchema)
    schedule_supported: bool = False
    schedule_applied: bool = False
    release_reached: bool = False
    latest_version: str = ""
    latest_platform: str = ""
    update_available: bool = False
    update_required: bool = False
    update_state: UpdateState = UpdateState.UP_TO_DATE

    @classmethod
    def of(cls, agent: Agent, releases: AgentReleases) -> AgentResponse:
        response = cls.model_validate(agent)
        response.latest_version = releases.latest_version
        response.latest_platform = releases.latest_platform
        response.update_available = releases.outdated(agent.agent_version)
        response.update_required = releases.requires_update(agent.agent_version)
        response.schedule_supported = agent.can(AgentCapability.SCHEDULE)
        response.schedule_applied = agent.platform.schedule == agent.update_schedule
        server = ServerUpdate(agent, releases)
        response.platform = server.pinned(response.platform)
        response.update_state = server.state(response.platform)
        response.release_reached = server.reached()
        return response


class AgentUpdateResponse(Schema):
    job_id: uuid.UUID
    from_version: str
    to_version: str


class PlacementOptionsResponse(Schema):
    agents: list[AgentResponse]


class CreateEnrollmentTokenRequest(Schema):
    label: Label = ""
    timezone: TimeZoneName = ""


class EnrollmentTokenResponse(Schema):
    id: uuid.UUID
    label: str
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    agent_pk: uuid.UUID | None

    @classmethod
    def from_token(cls, token: EnrollmentToken) -> EnrollmentTokenResponse:
        return cls(
            id=token.id,
            label=token.label,
            created_at=token.created_at,
            expires_at=token.expires_at,
            used_at=token.used_at,
            agent_pk=token.agent_pk,
        )


class IssuedEnrollmentTokenResponse(EnrollmentTokenResponse):
    """Carries the plaintext token, returned exactly once at creation."""

    token: str


class EnrollAgentRequest(Schema):
    """`private` comes from the installer, the only place that knows the machine's network.

    `public_key` is the public half of the agent's own NATS key; the seed never leaves
    the machine. Required: a server without one would get the wider grants of the
    oldest agents, which only a server enrolled before keys existed still holds.
    """

    token: Secret
    agent_id: DnsLabel
    private: bool = False
    public_key: NatsUserKey = Field(min_length=1)


class AgentProxyConfig(Schema):
    """Handed over at enrolment because the proxy needs a hostname for its certificate
    as soon as it starts. Holds no credential: the orchestrator keeps the DNS token.
    `tls_mode` follows the network declared at enrolment; a private server cannot pass
    HTTP-01.
    """

    base_domain: str
    secondary_domains: list[str]
    acme_email: str
    staging: bool
    dashboard_enabled: bool
    dashboard_domain: str
    tls_mode: str = str(TlsMode.ACME_HTTP)


class EnrollAgentResponse(Schema):
    """`nats_jwt` for an agent that sent its key, `nats_creds` otherwise. An empty
    `nats_url` keeps the address the installer wrote."""

    agent_pk: uuid.UUID
    agent_id: str
    org_id: uuid.UUID | None
    nats_creds: str | None = None
    nats_jwt: str = ""
    nats_url: str = ""
    proxy: AgentProxyConfig | None = None


class StatusReply(Schema):
    ok: bool = True


class ServerNetworkRequest(Schema):
    """Only the leftmost label of `local_domain` is chosen: `acme` and `acme.dooservice.sh`
    are the same, and anything outside the platform's domain is refused. Empty keeps a
    public server on the platform's domain and is refused for a private one.
    """

    network: Literal["public", "private"]
    local_domain: TextLine = ""


class ReleaseNoteResponse(Schema):
    kind: str
    version: str
    date: str = ""
    platform: str = ""
    lines: dict[str, list[str]] = Field(default_factory=dict)


class RolloutResponse(Schema):
    version: str = ""
    platform: str = ""
    urgent: bool = False
    halted: bool = False
    notes: list[ReleaseNoteResponse] = Field(default_factory=list)

    @classmethod
    def of(cls, manifest: ReleaseManifest | None) -> RolloutResponse:
        if manifest is None:
            return cls()
        return cls(
            version=manifest.version,
            platform=manifest.platform,
            urgent=manifest.urgent,
            halted=manifest.halted,
            notes=[ReleaseNoteResponse(**msgspec.to_builtins(note)) for note in manifest.notes],
        )


class SharedApplyResponse(Schema):
    job_id: uuid.UUID


class AgentMetricResponse(Schema):
    at: datetime
    cpu_percent: float | None
    mem_percent: float | None
    mem_used_gb: float | None
    disk_used_gb: float | None
