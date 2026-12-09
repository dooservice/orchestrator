from __future__ import annotations

from typing import Annotated

from dooservice_kernel.dependencies import AppConfig
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.audit.api import ProjectActionsDep
from dooservice_orchestrator.modules.bus.api import AppQueries
from dooservice_orchestrator.modules.domains.api import PlatformDomainConfig
from dooservice_orchestrator.modules.projects.api import GitHubIntegrationDep
from dooservice_orchestrator.modules.storage.api import BackupStorageDep, UnsealedDownloads

from .backups import EnvironmentBackups
from .custom_domains import CustomDomains
from .deployments import DeploymentHistory
from .service import EnvironmentService


class EnvironmentsDependencies:
    @staticmethod
    def provide_environment_service(request: Request) -> EnvironmentService:
        return EnvironmentService.of(request.app)

    @staticmethod
    def provide_custom_domains(queries: AppQueries, config: AppConfig, agents: AgentRepositoryDep) -> CustomDomains:
        return CustomDomains(queries, config.section(PlatformDomainConfig), agents)

    @staticmethod
    def provide_deployment_history(queries: AppQueries, github: GitHubIntegrationDep) -> DeploymentHistory:
        return DeploymentHistory(queries, github)

    @staticmethod
    def provide_environment_backups(
        request: Request,
        queries: AppQueries,
        storage: BackupStorageDep,
        agents: AgentRepositoryDep,
        audit: ProjectActionsDep,
    ) -> EnvironmentBackups:
        unsealed = Ports.of(request.app).get(UnsealedDownloads)
        return EnvironmentBackups(queries, storage, agents, unsealed, audit)


EnvironmentServiceDep = Annotated[EnvironmentService, Depends(EnvironmentsDependencies.provide_environment_service)]
CustomDomainsDep = Annotated[CustomDomains, Depends(EnvironmentsDependencies.provide_custom_domains)]
DeploymentHistoryDep = Annotated[DeploymentHistory, Depends(EnvironmentsDependencies.provide_deployment_history)]
EnvironmentBackupsDep = Annotated[EnvironmentBackups, Depends(EnvironmentsDependencies.provide_environment_backups)]
