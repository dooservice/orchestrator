from __future__ import annotations

import time
import uuid

from dooservice_kernel.events import Events

from ..constants import AGENT_OFFLINE_AFTER_SECONDS
from ..domain import Agent
from ..events import AgentChanged


class AgentChanges:
    """What each server's last heartbeat said, so only a change is announced: back after a
    silence, or another version. Kept in memory, so after a restart each server is announced once."""

    def __init__(self, events: Events | None) -> None:
        self.events = events
        self.heard: dict[uuid.UUID, tuple[float, str]] = {}

    async def heard_from(self, agent: Agent) -> None:
        now = time.monotonic()
        before = self.heard.get(agent.id)
        self.heard[agent.id] = (now, agent.agent_version)
        if self.events is None:
            return
        if before is None or before[1] != agent.agent_version or now - before[0] >= AGENT_OFFLINE_AFTER_SECONDS:
            await self.events.publish(AgentChanged(agent.id, agent.owner_org_id, agent.online, agent.agent_version))
