from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
from typing import Protocol

from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership, AgentPk

from .constants import AGENT_RENEWAL_AFTER_SECONDS, RENEWAL_CONCURRENCY
from .identity import AgentIdentity

log = logging.getLogger(__name__)


class CredentialDelivery(Protocol):
    async def deliver_to_agent(self, agent: Agent) -> AgentIdentity: ...


class Roster(Protocol):
    async def list_all(self) -> list[Agent]: ...

    async def record_credentials(
        self, agent_pk: AgentPk, issued_at: datetime, public_key: str | None = None
    ) -> None: ...


@dataclass
class Rollout:
    delivered: list[str] = field(default_factory=list)
    offline: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{len(self.delivered)} delivered"]
        if self.offline:
            parts.append(f"{len(self.offline)} offline")
        if self.failed:
            parts.append(f"{len(self.failed)} failed")
        return ", ".join(parts)


class FleetCredentials:
    def __init__(self, credentials: CredentialDelivery, agents: Roster) -> None:
        self.credentials = credentials
        self.agents = agents

    async def deliver_to_all(self) -> Rollout:
        rollout = await self.deliver(await self.agents.list_all())
        log.info("Credential rollout: %s", rollout.summary())
        return rollout

    async def deliver_due(self, now: datetime) -> Rollout:
        due = [agent for agent in await self.agents.list_all() if self.due(agent, now)]
        rollout = await self.deliver(due)
        if due:
            log.info("Credential renewal: %s", rollout.summary())
        return rollout

    @staticmethod
    def due(agent: Agent, now: datetime) -> bool:
        if agent.nats_issued_at is None:
            return True
        return (now - agent.nats_issued_at).total_seconds() >= AGENT_RENEWAL_AFTER_SECONDS

    async def deliver(self, agents: list[Agent]) -> Rollout:
        """Bounded concurrency, so one slow agent does not hold up the rest."""
        rollout = Rollout()
        gate = asyncio.Semaphore(RENEWAL_CONCURRENCY)

        async def one(agent: Agent) -> None:
            async with gate:
                await self._deliver(agent, rollout)

        await asyncio.gather(*(one(agent) for agent in agents))
        return rollout

    async def _deliver(self, agent: Agent, rollout: Rollout) -> None:
        if agent.ownership is not AgentOwnership.DEDICATED:
            return
        if not agent.online:
            rollout.offline.append(agent.agent_id)
            return
        try:
            await self.credentials.deliver_to_agent(agent)
            await self.agents.record_credentials(agent.id, datetime.now(UTC))
        except Exception as error:
            rollout.failed[agent.agent_id] = str(error)
            log.error("Could not deliver credentials to %s: %s", agent.agent_id, error)
            return
        rollout.delivered.append(agent.agent_id)
