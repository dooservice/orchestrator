"""Delivers the owner's update settings to a server.

Re-sent whenever a heartbeat shows the server has different ones, so a server that was
offline catches up; retries for one server are spaced by `RETRY_SECONDS`.
"""

from __future__ import annotations

import logging
import time

import msgspec

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import AgentCapability
from dooservice_protocol.jobs import JobKind

from ..constants import DELIVERY_TIMEOUT_SECONDS, RETRY_SECONDS
from ..domain import Agent

log = logging.getLogger(__name__)


class AgentSettingsDelivery:
    def __init__(self, transport: JobTransport) -> None:
        self.transport = transport
        self.tried: dict[str, float] = {}

    async def deliver(self, agent: Agent) -> bool:
        """False for an agent too old to know them."""
        if not agent.can(AgentCapability.PLATFORM):
            return False
        settings: dict = {"early_updates": agent.early_updates}
        if agent.can(AgentCapability.SCHEDULE):
            settings["schedule"] = msgspec.to_builtins(agent.update_schedule)
        await self.transport.request_agent(
            agent.agent_id, str(JobKind.AGENT_SETTINGS), settings, timeout=DELIVERY_TIMEOUT_SECONDS
        )
        return True

    @staticmethod
    def heard(agent: Agent) -> bool:
        hours_heard = not agent.can(AgentCapability.SCHEDULE) or agent.platform.schedule == agent.update_schedule
        return agent.platform.early == agent.early_updates and hours_heard

    async def reconcile(self, agent: Agent) -> None:
        if self.heard(agent) or not agent.can(AgentCapability.PLATFORM):
            return
        if time.monotonic() - self.tried.get(agent.agent_id, -RETRY_SECONDS) < RETRY_SECONDS:
            return
        self.tried[agent.agent_id] = time.monotonic()
        try:
            await self.deliver(agent)
        except Exception:
            log.warning("could not give %s its update settings", agent.agent_id, exc_info=True)
