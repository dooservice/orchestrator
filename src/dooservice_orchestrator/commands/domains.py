"""The platform's domain: telling servers about it, and adopting the names they serve."""

from __future__ import annotations

import logging

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.api import NatsJobTransport
from dooservice_orchestrator.modules.domains.adoption import HostnameAdoption
from dooservice_orchestrator.modules.domains.config import PlatformDomainConfig
from dooservice_orchestrator.modules.domains.delivery import ProxyConfigDelivery
from dooservice_orchestrator.modules.domains.fleet import FleetProxyConfig
from dooservice_orchestrator.modules.domains.service import PlatformDomains
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.projects.repository import ProjectRepository

log = logging.getLogger(__name__)


class DomainsCommands:
    async def platform_domain(self) -> None:
        """Tell every registered agent which domain it serves, and reconcile the hostnames.

        Agents only learn the domain at enrollment, so run this after every config change.
        """
        config = OrchestratorSettings.load()
        if not config.section(PlatformDomainConfig).enabled:
            print("No platform domain configured: set platform_domain.base_domain in config.toml.")
            return

        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        domains = PlatformDomains.from_config(config.section(PlatformDomainConfig))
        await engine.init()
        await transport.connect()
        try:
            agents = AgentRepository()
            rollout = await FleetProxyConfig(
                ProxyConfigDelivery(config.section(PlatformDomainConfig), transport), agents
            ).deliver_to_all()
            fleet = await agents.list_all()
            addresses = {agent.id: agent.server_ip for agent in fleet}
            suffixes = {agent.id: agent.domain_suffix for agent in fleet if agent.domain_suffix}
            reconciliation = await domains.reconcile(addresses, suffixes)
        finally:
            await domains.close()
            await transport.close()
            await engine.close()

        print(f"Base domain: {config.section(PlatformDomainConfig).base_domain}")
        print(f"Agents:    {rollout.summary()}")
        print(f"Hostnames: {reconciliation.summary()}")
        for agent_id in rollout.offline:
            print(f"  offline: {agent_id}")
        for agent_id, error in rollout.failed.items():
            print(f"  failed:  {agent_id} — {error}")
        for fqdn, error in reconciliation.failed.items():
            print(f"  failed:  {fqdn} — {error}")
        if rollout.offline:
            print("\nThe agents above still serve the previous domain. Run this again once they are up.")

    async def hostnames(self, *, apply: bool = False) -> None:
        """Record the names the fleet is already serving.

        Reports by default. With --apply a DNS entry is only touched if it disagrees with
        where the server actually is.

        Args:
            apply: Write the rows, instead of listing what would be written.
        """
        config = OrchestratorSettings.load()
        if not config.section(PlatformDomainConfig).enabled:
            print("No platform domain configured: set platform_domain.base_domain in config.toml.")
            return

        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        domains = PlatformDomains.from_config(config.section(PlatformDomainConfig))
        await engine.init()
        await transport.connect()
        try:
            outcome = await HostnameAdoption(domains, transport, AgentRepository(), ProjectRepository()).run(
                apply=apply
            )
        finally:
            await domains.close()
            await transport.close()
            await engine.close()

        print(f"\n{outcome.summary()}")
        for fqdn in outcome.adopted:
            print(f"  {'adopted' if apply else 'would adopt'}: {fqdn}")
        for fqdn in outcome.foreign:
            print(f"  not ours:    {fqdn}")
        for project_name in outcome.unreachable:
            print(f"  unreachable: {project_name}")
        for subject, error in outcome.refused.items():
            print(f"  refused:     {subject} — {error}")
        if outcome.adopted and not apply:
            print("\nNothing was written. Pass --apply to record them.")
        if outcome.unreachable:
            print("\nThose servers were off. Running this again finishes the job — it is idempotent.")
