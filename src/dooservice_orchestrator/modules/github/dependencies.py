from __future__ import annotations

from typing import Annotated

from dooservice_kernel.dependencies import AppConfig
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcherDep
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort, ProjectHoldPort

from .client import GitHubApiClient
from .config import GitHubConfig
from .errors import GitHubNotConfiguredError
from .repo_admin import RepoAdmin
from .repository import GitHubLinkRepository, GitHubTokenRepository
from .service import GitHubIntegrationService
from .webhook import WebhookService


class GithubDependencies:
    @staticmethod
    def provide_token_repository(request: Request) -> GitHubTokenRepository:
        return GitHubTokenRepository(Ports.of(request.app).get(TokenCipher))

    @staticmethod
    def provide_link_repository() -> GitHubLinkRepository:
        return GitHubLinkRepository()

    @staticmethod
    def provide_github_client(config: AppConfig) -> GitHubApiClient:
        if not config.section(GitHubConfig).configured:
            raise GitHubNotConfiguredError()
        return GitHubApiClient(config.section(GitHubConfig).client_id, config.section(GitHubConfig).client_secret)

    @staticmethod
    def provide_repo_admin(request: Request, config: AppConfig) -> RepoAdmin:
        return RepoAdmin.of(request.app, config)

    @staticmethod
    def provide_github_integration(request: Request) -> GitHubIntegrationService:
        return Ports.of(request.app).get(GitHubIntegrationService)

    @staticmethod
    def provide_webhook_service(
        config: AppConfig,
        links: GitHubLinkRepositoryDep,
        agents: AgentRepositoryDep,
        dispatcher: JobDispatcherDep,
        request: Request,
    ) -> WebhookService:
        return WebhookService(
            config.section(GitHubConfig).webhook_secret,
            links,
            agents,
            dispatcher,
            Ports.of(request.app).get(ProjectHoldPort),
            Ports.of(request.app).get(CodeReadingPort),
            Ports.of(request.app).get(GitHubIntegrationService).history,
            Ports.of(request.app).get(JobTransport),
        )


GitHubTokenRepositoryDep = Annotated[GitHubTokenRepository, Depends(GithubDependencies.provide_token_repository)]
GitHubLinkRepositoryDep = Annotated[GitHubLinkRepository, Depends(GithubDependencies.provide_link_repository)]


GitHubClientDep = Annotated[GitHubApiClient, Depends(GithubDependencies.provide_github_client)]


RepoAdminDep = Annotated[RepoAdmin, Depends(GithubDependencies.provide_repo_admin)]


GitHubIntegrationServiceDep = Annotated[
    GitHubIntegrationService, Depends(GithubDependencies.provide_github_integration)
]


WebhookServiceDep = Annotated[WebhookService, Depends(GithubDependencies.provide_webhook_service)]
