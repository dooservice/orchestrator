from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import logging
import uuid

from dooservice_kernel.events import Events
from dooservice_transport.protocol.messages import AgentHeartbeat
import msgspec

from dooservice_orchestrator.modules.bus.constants import ORCHESTRATOR_QUEUE
from dooservice_orchestrator.modules.bus.ports import JobTransport, Message
from dooservice_orchestrator.modules.domains.api import ServerWildcard
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.jobs.ports import CreationRoom
from dooservice_protocol import AgentCapability

from ..constants import CAPABILITIES_COLUMN_LENGTH, HEARTBEAT_SUBJECT
from ..domain import Agent, AgentPlatform
from ..history import MetricsHistory
from ..ports import UsagePort
from ..repository import AgentRepository
from .changes import AgentChanges
from .cut_off import CutOffJobs
from .settings import AgentSettingsDelivery

log = logging.getLogger(__name__)


class AnnouncedCapabilities:
    """The full list overflows the legacy column, and an overflowing write would drop the
    heartbeat. The legacy column keeps the whole names that fit, for a rolled-back orchestrator."""

    @staticmethod
    def fitting(capabilities: list[str]) -> str:
        kept: list[str] = []
        for name in sorted(capabilities):
            if len(" ".join([*kept, name])) > CAPABILITIES_COLUMN_LENGTH:
                break
            kept.append(name)
        return " ".join(kept)


class HeartbeatListener:
    def __init__(
        self,
        transport: JobTransport,
        agents: AgentRepository,
        usage: UsagePort,
        domains: PlatformDomainsPort,
        events: Events | None = None,
        *,
        room: CreationRoom,
    ) -> None:
        self.transport = transport
        self.changes = AgentChanges(events)
        self.agents = agents
        self.usage = usage
        self.domains = domains
        self.settings = AgentSettingsDelivery(transport)
        self.cut_off = CutOffJobs(JobRepository(), domains, room)
        self.subscription = None
        self.following: dict[uuid.UUID, asyncio.Task] = {}
        self.pointed: dict[uuid.UUID, tuple[str, str]] = {}

    async def start(self) -> None:
        self.subscription = await self.transport.nats_connection().subscribe(
            HEARTBEAT_SUBJECT, queue=ORCHESTRATOR_QUEUE, cb=self.on_message
        )
        log.info("heartbeat listener started")

    async def stop(self) -> None:
        if self.subscription is not None:
            await self.subscription.unsubscribe()
            self.subscription = None
        for task in self.following.values():
            task.cancel()

    async def on_message(self, message: Message) -> None:
        """Trust the subject, not the body: NATS lets an agent publish only on its own
        subject. A body naming another agent is dropped, and so is a heartbeat from an
        agent with no row, so a deleted server cannot come back by sending one.
        """
        try:
            heartbeat = msgspec.json.decode(message.data, type=AgentHeartbeat)
            speaker = self.speaker_of(message.subject)
            if heartbeat.agent_id != speaker:
                log.warning("dropped a heartbeat on %s that called itself %s", message.subject, heartbeat.agent_id)
                return
            agent = await self.agents.update_from_heartbeat(speaker, self.telemetry(heartbeat))
            if agent is None:
                log.info("dropped a heartbeat from %s, which is not enrolled", speaker)
                return
            await self.usage.record(heartbeat, agent.id)
            await MetricsHistory().keep(agent)
            await self.cut_off.settle(agent, heartbeat)
            await self.changes.heard_from(agent)
            self.follow_up(agent)
        except Exception:
            log.exception("failed to process heartbeat on %s", message.subject)

    def follow_up(self, agent: Agent) -> None:
        """Runs outside the heartbeat path: heartbeats are handled one at a time, and these
        calls to the DNS provider and the agent would hold back every other server. At
        most one per server; a heartbeat that finds one running skips it.
        """
        running = self.following.get(agent.id)
        if running is not None and not running.done():
            return
        self.following[agent.id] = asyncio.create_task(
            self.followed(agent), name=f"heartbeat follow-up {agent.agent_id}"
        )

    async def settled(self) -> None:
        await asyncio.gather(*self.following.values(), return_exceptions=True)

    async def followed(self, agent: Agent) -> None:
        try:
            where = (agent.server_ip, agent.domain_suffix)
            if self.pointed.get(agent.id) != where and await self.point_records_at(agent):
                self.pointed[agent.id] = where
            await self.settings.reconcile(agent)
        except Exception:
            log.exception("could not follow up the heartbeat of %s", agent.agent_id)

    @staticmethod
    def speaker_of(subject: str) -> str:
        parts = subject.split(".")
        return parts[1] if len(parts) == 3 else ""

    async def point_records_at(self, agent: Agent) -> bool:
        """One record per environment; the machine itself has no name, and any it still
        holds is withdrawn. Run on a server's first heartbeat after a start and when its
        address or domain changes; the daily reconciliation repairs any other drift. Never
        fatal: false, and the next heartbeat tries again.
        """
        try:
            await self.domains.retract(HostnameOwner.AGENT, agent.agent_id)
            await self.domains.republish_for_agent(
                agent.id,
                agent.server_ip,
                suffix=agent.domain_suffix,
            )
            await ServerWildcard(self.domains).keep(agent.agent_id, agent.id, agent.server_ip, agent.domain_suffix)
        except Exception:
            log.exception("could not point this server's records at %s", agent.server_ip)
            return False
        return True

    def telemetry(self, heartbeat: AgentHeartbeat) -> dict:
        last_backup_at: datetime | None = None
        if heartbeat.last_backup_at:
            parsed = datetime.fromisoformat(heartbeat.last_backup_at)
            last_backup_at = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        return {
            "name": heartbeat.agent_id,
            "region": heartbeat.region,
            "server_ip": heartbeat.server_ip,
            "uptime_seconds": heartbeat.uptime_seconds,
            "last_backup_at": last_backup_at,
            "last_backup_ok": heartbeat.last_backup_ok,
            "cpu_percent": heartbeat.cpu_percent,
            "mem_percent": heartbeat.mem_percent,
            "mem_used_gb": heartbeat.mem_used_gb,
            "mem_total_gb": heartbeat.mem_total_gb,
            "disk_used_gb": heartbeat.disk_used_gb,
            "disk_total_gb": heartbeat.disk_total_gb,
            "capabilities": AnnouncedCapabilities.fitting(heartbeat.capabilities),
            "announced_capabilities": " ".join(sorted(heartbeat.capabilities)),
            "sealing_key": heartbeat.sealing_key,
            "agent_version": heartbeat.agent_version[:32],
            "update_failed": heartbeat.update_failed[:32],
            "gitd_installed": heartbeat.gitd.installed,
            "gitd_version": heartbeat.gitd.version[:32],
            "gitd_pools_bytes": max(heartbeat.gitd.pools_bytes, 0),
            "platform": self.platform_of(heartbeat),
            "infrastructure": json.dumps(heartbeat.infrastructure) if heartbeat.infrastructure is not None else "",
        }

    @staticmethod
    def platform_of(heartbeat: AgentHeartbeat) -> str:
        """Empty from agents without the capability: decoded defaults would read as up to
        date, and default update hours as applied."""
        if AgentCapability.PLATFORM not in heartbeat.capabilities:
            return ""
        report = msgspec.convert(msgspec.to_builtins(heartbeat.platform), AgentPlatform)
        if AgentCapability.SCHEDULE not in heartbeat.capabilities:
            report = msgspec.structs.replace(report, schedule=None)
        return msgspec.json.encode(report).decode()
