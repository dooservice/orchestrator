"""Recording the names servers already answer on but the orchestrator has no row for.

The hostname the instance actually serves becomes the row, not one derived again here.
Idempotent: `publish` only reaches the DNS provider when something changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.projects.domain import ProjectAgent
from dooservice_protocol import ListedEnvironment

from .constants import QUERY_TIMEOUT_SECONDS
from .domain import HostnameOwner
from .ports import ProjectList, ServerList
from .repository import PublishedHostnameRepository
from .service import PlatformDomains

log = logging.getLogger(__name__)


@dataclass
class Adoption:
    """`unreachable` is fixed by running again; `refused` needs somebody to look."""

    adopted: list[str] = field(default_factory=list)
    known: int = 0
    projects: int = 0
    foreign: list[str] = field(default_factory=list)
    unreachable: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{len(self.adopted)} adopted", f"{self.projects} projects asked", f"{self.known} already on file"]
        if self.foreign:
            parts.append(f"{len(self.foreign)} on a domain of their own")
        if self.unreachable:
            parts.append(f"{len(self.unreachable)} unreachable")
        if self.refused:
            parts.append(f"{len(self.refused)} refused")
        return ", ".join(parts)


class HostnameAdoption:
    def __init__(
        self,
        domains: PlatformDomains,
        transport: JobTransport,
        agents: ServerList,
        projects: ProjectList,
    ) -> None:
        self.domains = domains
        self.transport = transport
        self.agents = agents
        self.projects = projects

    async def run(self, apply: bool = False) -> Adoption:
        outcome = Adoption()
        mappings = await self.projects.list_all()
        for agent in await self.agents.list_all():
            for mapping in [row for row in mappings if row.agent_id == agent.id]:
                outcome.projects += 1
                await self.adopt_project(agent, mapping, apply, outcome)
        log.info("Hostname adoption: %s", outcome.summary())
        return outcome

    async def adopt_project(self, agent: Agent, mapping: ProjectAgent, apply: bool, outcome: Adoption) -> None:
        environments = await self.environments_of(agent, mapping, outcome)
        for environment in environments:
            await self.adopt_environment(agent, mapping, environment, apply, outcome)

    async def environments_of(self, agent: Agent, mapping: ProjectAgent, outcome: Adoption) -> list[ListedEnvironment]:
        try:
            reply = await AgentQueries(self.transport).environments(
                agent.agent_id, mapping.project_name, mapping.project_id, timeout=QUERY_TIMEOUT_SECONDS
            )
        except TimeoutError:
            outcome.unreachable.append(mapping.project_name)
            return []
        except Exception as error:
            message = str(error)
            if "no responders" in message.lower() or "timeout" in message.lower():
                outcome.unreachable.append(mapping.project_name)
            else:
                outcome.refused[mapping.project_name] = message
                log.warning(
                    "%s refused to list the environments of %s: %s",
                    agent.agent_id,
                    mapping.project_name,
                    message,
                )
            return []
        return reply.environments

    async def adopt_environment(
        self, agent: Agent, mapping: ProjectAgent, environment: ListedEnvironment, apply: bool, outcome: Adoption
    ) -> None:
        """A customer's own domain is skipped: we cannot write in that zone."""
        environment_id = str(environment.id)
        fqdn = environment.config.primary_domain
        if not fqdn:
            return
        if await PublishedHostnameRepository.find(HostnameOwner.ENVIRONMENT, environment_id) is not None:
            outcome.known += 1
            return

        root = agent.domain_suffix or self.domains.base_domain
        if not fqdn.endswith(f".{root}"):
            outcome.foreign.append(fqdn)
            return

        outcome.adopted.append(fqdn)
        if not apply:
            return
        try:
            await self.domains.publish(
                fqdn.removesuffix(f".{root}"),
                agent.server_ip,
                HostnameOwner.ENVIRONMENT,
                environment_id,
                project_id=mapping.project_id,
                agent_pk=agent.id,
                suffix=agent.domain_suffix,
            )
        except Exception as error:
            outcome.adopted.remove(fqdn)
            outcome.refused[fqdn] = str(error)
