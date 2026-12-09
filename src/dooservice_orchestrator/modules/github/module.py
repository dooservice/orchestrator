from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.config import Config
from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort

from .client import GitHubApiClient
from .config import GitHubConfig
from .repository import GitHubLinkRepository, GitHubTokenRepository
from .router import DeployKeyController, GitHubController
from .service import GitHubIntegrationService
from .webhook_router import WebhookController


class GitHubModule(Module):
    name = "github"
    provides = (
        TokenCipher,
        GitHubIntegrationService,
        GitHubIntegrationPort,
    )
    config_sections = (GitHubConfig,)
    orm_model_modules = ("dooservice_orchestrator.modules.github.models",)

    def __init__(self) -> None:
        self.routers = (GitHubController().router, DeployKeyController().router)
        self.root_routers = (WebhookController().router,)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {EnvironmentRemoved: self.environment_removed}

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await GitHubLinkRepository().forget_environment(event.project_id, event.environment_id)

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        ports.provide(TokenCipher, TokenCipher.of(config))
        github = config.section(GitHubConfig)
        integration = GitHubIntegrationService(
            config,
            GitHubApiClient(github.client_id, github.client_secret),
            GitHubLinkRepository(),
            GitHubTokenRepository(ports.get(TokenCipher)),
            ports.get(JobTransport),
        )
        ports.provide(GitHubIntegrationService, integration)
        ports.provide(GitHubIntegrationPort, integration)
