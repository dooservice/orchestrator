from __future__ import annotations

from typing import Annotated

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.access.api import AccessServiceDep
from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.certificates.api import CertificateService
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.api import JobDispatcherDep
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort, ProjectQuotaPort, ProjectResourcesPort

from .ports import GitHubIntegrationPort
from .repository import ProjectRepository
from .service import ProjectService


class ProjectsDependencies:
    @staticmethod
    def provide_project_repository() -> ProjectRepository:
        return ProjectRepository()

    @staticmethod
    def provide_github_integration(request: Request) -> GitHubIntegrationPort:
        return Ports.of(request.app).get(GitHubIntegrationPort)

    @staticmethod
    def provide_project_service(
        request: Request,
        transport: AppTransport,
        projects: ProjectRepositoryDep,
        agents: AgentRepositoryDep,
        access_service: AccessServiceDep,
        github: GitHubIntegrationDep,
        dispatcher: JobDispatcherDep,
        orgs: OrgServiceDep,
    ) -> ProjectService:
        return ProjectService(
            transport,
            projects,
            agents,
            access_service,
            github,
            dispatcher,
            orgs,
            Ports.of(request.app).get(ProjectResourcesPort),
            Ports.of(request.app).get(PlatformDomainsPort),
            Ports.of(request.app).get(CodeReadingPort),
            Ports.of(request.app).get(ProjectQuotaPort),
            Ports.of(request.app).get(CertificateService),
            Ports.of(request.app).get(Events),
        )


ProjectRepositoryDep = Annotated[ProjectRepository, Depends(ProjectsDependencies.provide_project_repository)]


GitHubIntegrationDep = Annotated[GitHubIntegrationPort, Depends(ProjectsDependencies.provide_github_integration)]


ProjectServiceDep = Annotated[ProjectService, Depends(ProjectsDependencies.provide_project_service)]
