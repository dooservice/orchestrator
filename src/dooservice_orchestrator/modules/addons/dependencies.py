from __future__ import annotations

from typing import Annotated

from dooservice_kernel.dependencies import AppConfig
from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.api import AgentReleases, AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.github.api import (
    GitHubApiClient,
    GitHubAppTokens,
    GitHubConfig,
    GitHubLinkRepository,
    GitHubTokenRepository,
    RepoAdmin,
)
from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository

from .reading import CodeReading
from .repository import ProjectRepoRepository, SubmoduleRepository
from .service import SubmoduleService
from .updates import SubmoduleUpdates


class AddonsDependencies:
    @staticmethod
    def repo_admin(app, config) -> RepoAdmin:
        return RepoAdmin(
            GitHubApiClient(config.section(GitHubConfig).client_id, config.section(GitHubConfig).client_secret),
            GitHubLinkRepository(),
            GitHubTokenRepository(Ports.of(app).get(TokenCipher)),
            AgentRepository(),
            GitHubAppTokens(config.section(GitHubConfig)),
        )

    @staticmethod
    def build_submodule_service(app, config) -> SubmoduleService:
        ports = Ports.of(app)
        return SubmoduleService(
            ports.get(JobTransport),
            SubmoduleRepository(),
            ProjectRepoRepository(),
            AddonsDependencies.repo_admin(app, config),
            JobDispatcher(ports.get(JobTransport), JobRepository(), ports.get(AgentReleases), ports.get(Events)),
        )

    @staticmethod
    def build_code_reading(app, config) -> CodeReading:
        return CodeReading(
            Ports.of(app).get(JobTransport), AddonsDependencies.repo_admin(app, config), ProjectRepoRepository()
        )

    @staticmethod
    def provide_submodule_service(request: Request, config: AppConfig) -> SubmoduleService:
        return AddonsDependencies.build_submodule_service(request.app, config)

    @staticmethod
    def provide_submodule_updates(request: Request, config: AppConfig) -> SubmoduleUpdates:
        return SubmoduleUpdates(AddonsDependencies.build_submodule_service(request.app, config), JobRepository())


SubmoduleServiceDep = Annotated[SubmoduleService, Depends(AddonsDependencies.provide_submodule_service)]
SubmoduleUpdatesDep = Annotated[SubmoduleUpdates, Depends(AddonsDependencies.provide_submodule_updates)]
