"""A customer's own domain on one of its environments, set, checked and removed on its server.

Names under the platform's domains, including those given to private-network servers, are
refused: the platform answers for them, and a customer pointing one at an environment would
take it from whoever it was given to.
"""

from __future__ import annotations

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.domains.api import PlatformDomainConfig
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .errors import CustomDomainNotAllowedError
from .schemas import CustomDomainReply, DomainRemovedResponse


class CustomDomains:
    def __init__(self, queries: AgentQueries, platform: PlatformDomainConfig, agents: AgentRepository) -> None:
        self.queries = queries
        self.platform = platform
        self.agents = agents

    async def set(self, access: ProjectAccess, environment_id: str, domain: str) -> CustomDomainReply:
        ours = {self.platform.base_domain, *self.platform.secondary_domains, *await self.agents.domains_in_use()}
        if any(domain == root or domain.endswith(f".{root}") for root in ours if root):
            raise CustomDomainNotAllowedError(domain)
        reply = await self.queries.set_domain(access.agent_id, environment_id, domain)
        return CustomDomainReply.model_validate(reply)

    async def verify(self, access: ProjectAccess, environment_id: str) -> CustomDomainReply:
        return CustomDomainReply.model_validate(await self.queries.verify_domain(access.agent_id, environment_id))

    async def remove(self, access: ProjectAccess, environment_id: str) -> DomainRemovedResponse:
        return DomainRemovedResponse.model_validate(await self.queries.remove_domain(access.agent_id, environment_id))
