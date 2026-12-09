from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from dooservice_kernel.security import TokenGenerator
from fastapi import Depends, Request

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep

from .enrolment.service import AgentDirectory, EnrollmentService
from .fleet.settings import AgentSettingsDelivery
from .ports import AgentAccessPort, ServerDomainPort
from .releases.releases import AgentReleases
from .repository import AgentRepository, EnrollmentTokenRepository


class AgentsDependencies:
    @staticmethod
    def provide_agent_repository() -> AgentRepository:
        return AgentRepository()

    @staticmethod
    def provide_enrollment_token_repository() -> EnrollmentTokenRepository:
        return EnrollmentTokenRepository()

    @staticmethod
    def provide_server_domains(request: Request) -> ServerDomainPort:
        return Ports.of(request.app).get(PlatformDomainsPort)

    @staticmethod
    def provide_enrollment_service(
        agents: AgentRepositoryDep, tokens: EnrollmentTokenRepositoryDep, domains: ServerDomainPortDep
    ) -> EnrollmentService:
        return EnrollmentService(agents, tokens, TokenGenerator(), domains)

    @staticmethod
    def provide_agent_access_port(request: Request) -> AgentAccessPort:
        return Ports.of(request.app).get(AgentAccessPort)

    @staticmethod
    def provide_agent_directory(
        agents: AgentRepositoryDep,
        orgs: OrgServiceDep,
        access: AgentAccessPortDep,
    ) -> AgentDirectory:
        return AgentDirectory(agents, orgs, access)

    @staticmethod
    def provide_agent_releases(request: Request) -> AgentReleases:
        return Ports.of(request.app).get(AgentReleases)

    @staticmethod
    def provide_agent_settings_delivery(request: Request) -> AgentSettingsDelivery:
        return AgentSettingsDelivery(Ports.of(request.app).get(JobTransport))


AgentRepositoryDep = Annotated[AgentRepository, Depends(AgentsDependencies.provide_agent_repository)]


EnrollmentTokenRepositoryDep = Annotated[
    EnrollmentTokenRepository, Depends(AgentsDependencies.provide_enrollment_token_repository)
]


ServerDomainPortDep = Annotated[ServerDomainPort, Depends(AgentsDependencies.provide_server_domains)]


EnrollmentServiceDep = Annotated[EnrollmentService, Depends(AgentsDependencies.provide_enrollment_service)]


AgentAccessPortDep = Annotated[AgentAccessPort, Depends(AgentsDependencies.provide_agent_access_port)]


AgentDirectoryDep = Annotated[AgentDirectory, Depends(AgentsDependencies.provide_agent_directory)]


AgentReleasesDep = Annotated[AgentReleases, Depends(AgentsDependencies.provide_agent_releases)]


AgentSettingsDeliveryDep = Annotated[AgentSettingsDelivery, Depends(AgentsDependencies.provide_agent_settings_delivery)]
