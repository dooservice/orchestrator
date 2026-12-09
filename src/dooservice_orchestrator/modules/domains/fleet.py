"""Pushing a domain change in the config file to every server over the bus.

An offline server is not a failure: it is told at its next enrollment or push.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from dooservice_orchestrator.modules.agents.domain import Agent

from .delivery import ProxyConfigDelivery
from .ports import ServerList

log = logging.getLogger(__name__)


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


class FleetProxyConfig:
    def __init__(self, delivery: ProxyConfigDelivery, agents: ServerList) -> None:
        self.delivery = delivery
        self.agents = agents

    async def deliver_to_all(self) -> Rollout:
        rollout = Rollout()
        for agent in await self.agents.list_all():
            await self.deliver(agent, rollout)
        log.info("Proxy config rollout: %s", rollout.summary())
        return rollout

    async def deliver(self, agent: Agent, rollout: Rollout) -> None:
        if not agent.online:
            rollout.offline.append(agent.agent_id)
            return
        try:
            await self.delivery.deliver_to_agent(agent)
        except Exception as error:
            rollout.failed[agent.agent_id] = str(error)
            log.error("Could not deliver proxy config to %s: %s", agent.agent_id, error)
            return
        rollout.delivered.append(agent.agent_id)
