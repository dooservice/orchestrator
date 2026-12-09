"""Every capable server is asked hourly; the server decides what is due."""

from __future__ import annotations

import asyncio
import logging

from dooservice_kernel.periodic import Periodic

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_protocol import AgentCapability, CollectorTrigger

from .constants import ASK_EVERY_SECONDS, ROUND_CONCURRENCY
from .service import CollectorService

log = logging.getLogger(__name__)


class CollectorRounds(Periodic):
    def __init__(self, collector: CollectorService, agents: AgentRepository) -> None:
        self.collector = collector
        self.agents = agents
        super().__init__("collector", self.sweep, every=ASK_EVERY_SECONDS, first_after=ASK_EVERY_SECONDS, jitter=0)

    async def sweep(self) -> int:
        """Bounded concurrency, so a server that hangs holds only its own place."""
        asked = [
            agent for agent in await self.agents.list_all() if agent.online and agent.can(AgentCapability.COLLECTOR)
        ]
        room = asyncio.Semaphore(ROUND_CONCURRENCY)
        answers = await asyncio.gather(*(self.ask(agent, room) for agent in asked))
        return sum(answers)

    async def ask(self, agent: Agent, room: asyncio.Semaphore) -> int:
        async with room:
            try:
                return int(await self.collector.run(agent, CollectorTrigger.SCHEDULED) is not None)
            except Exception:
                log.warning("the collector of %s did not answer", agent.agent_id, exc_info=True)
                return 0
