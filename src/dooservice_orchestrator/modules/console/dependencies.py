from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.agents.api import AgentReleases, AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository
from dooservice_orchestrator.modules.nats_identity.api import CredentialService
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort

from .production_backup import ProductionConsoleBackup
from .repository import ConsoleSessionRepository
from .service import ConsoleService


class ConsoleDependencies:
    @staticmethod
    def provide_console_service(request: Request) -> ConsoleService:
        return ConsoleService(
            Ports.of(request.app).get(JobTransport),
            Ports.of(request.app).get(CredentialService),
            ConsoleSessionRepository(),
            AgentRepository(),
            Ports.of(request.app).get(GitHubIntegrationPort),
        )

    @staticmethod
    def build_console_backup(ports: Ports) -> ProductionConsoleBackup:
        transport = ports.get(JobTransport)
        return ProductionConsoleBackup(transport, JobDispatcher(transport, JobRepository(), ports.get(AgentReleases)))

    @staticmethod
    def provide_console_backup(request: Request) -> ProductionConsoleBackup:
        return ConsoleDependencies.build_console_backup(Ports.of(request.app))


ConsoleServiceDep = Annotated[ConsoleService, Depends(ConsoleDependencies.provide_console_service)]


ConsoleBackupDep = Annotated[ProductionConsoleBackup, Depends(ConsoleDependencies.provide_console_backup)]
