"""Retires unclaimed agents that never sent a heartbeat: no screen shows them, so nobody else would."""

from __future__ import annotations

import logging
from typing import Protocol
import uuid

from dooservice_kernel.periodic import Periodic

from ..constants import SWEEP_EVERY_SECONDS
from ..domain import AgentOwnership
from ..repository import AgentRepository
from .service import AgentDirectory

log = logging.getLogger(__name__)


class HostnameRetraction(Protocol):
    async def retract_agent(self, agent_pk: uuid.UUID) -> list[str]: ...


class StaleEnrollmentSweeper(Periodic):
    def __init__(self, domains: HostnameRetraction) -> None:
        self.domains = domains
        self.agents = AgentRepository()
        super().__init__("stale enrolments", self.sweep, every=SWEEP_EVERY_SECONDS)

    async def sweep(self) -> int:
        stale = [
            agent
            for agent in await self.agents.list_all()
            if agent.ownership is AgentOwnership.UNCLAIMED and AgentDirectory.gone_quiet(agent)
        ]
        for agent in stale:
            await self.agents.delete(agent.id)
            await self.domains.retract_agent(agent.id)
            log.info("retired %s, which registered and never reported", agent.agent_id)
        return len(stale)
