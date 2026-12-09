"""The names a platform-issued certificate covers.

A private server: every name it answers for. A public server with its own domain: only the
wildcard under it, which its proxy cannot get over HTTP; it gets every other name itself.
"""

from __future__ import annotations

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.constants import WILDCARD_LABEL
from dooservice_protocol import AgentCapability


class CertifiedNames:
    def __init__(self, hostnames: PublishedHostnameRepository) -> None:
        self.hostnames = hostnames

    async def of(self, agent: Agent) -> list[str]:
        if agent.private:
            return await self.hostnames.fqdns_for_agent(agent.id)
        if agent.domain_suffix and agent.can(AgentCapability.STATUS_PAGES):
            return [f"{WILDCARD_LABEL}.{agent.domain_suffix}"]
        return []
