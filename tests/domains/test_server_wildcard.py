"""A server with a domain of its own answers for every name under it, and its certificate
covers them: a private one with the rest of its names, a public one with the wildcard alone."""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.certificates.names import CertifiedNames
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.repository import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.domains.wildcard import ServerWildcard
from dooservice_orchestrator.testing.factories import Factory
from dooservice_protocol import AgentCapability


class Recording(NullPlatformDomains):
    def __init__(self) -> None:
        self.published: list[tuple[str, str, str]] = []
        self.retracted: list[tuple[str, str]] = []

    async def publish(
        self,
        label: str,
        target: str,
        owner_kind: HostnameOwner,
        owner_id: str,
        project_id: uuid.UUID | None = None,
        agent_pk: uuid.UUID | None = None,
        suffix: str = "",
    ) -> str:
        self.published.append((label, target, suffix))
        return f"{label}.{suffix}"

    async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str:
        self.retracted.append((owner_kind, owner_id))
        return ""


async def test_a_server_with_its_own_domain_takes_the_wildcard() -> None:
    domains = Recording()

    await ServerWildcard(domains).keep("vps-1", uuid.uuid4(), "203.0.113.10", "jotaenergy.dooservice.sh")

    assert domains.published == [("*", "203.0.113.10", "jotaenergy.dooservice.sh")]


async def test_one_that_gives_its_domain_up_loses_it() -> None:
    domains = Recording()

    await ServerWildcard(domains).keep("vps-1", uuid.uuid4(), "203.0.113.10", "")

    assert domains.published == []
    assert domains.retracted == [(HostnameOwner.SERVER_WILDCARD, "vps-1")]


async def test_a_public_server_is_certified_for_its_wildcard_alone(app, factory: Factory) -> None:
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(
        local_domain="jotaenergy.dooservice.sh", announced_capabilities=str(AgentCapability.STATUS_PAGES)
    )
    names = CertifiedNames(PublishedHostnameRepository())

    assert await names.of(await AgentRepository().get(agent.id)) == ["*.jotaenergy.dooservice.sh"]


async def test_without_status_pages_it_is_not_certified(app, factory: Factory) -> None:
    agent = await factory.agent()
    await AgentModel.filter(id=agent.id).update(local_domain="jotaenergy.dooservice.sh")
    names = CertifiedNames(PublishedHostnameRepository())

    assert await names.of(await AgentRepository().get(agent.id)) == []
