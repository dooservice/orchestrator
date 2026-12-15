from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved, EnvironmentsGone
from dooservice_orchestrator.modules.jobs.events import JobChanged
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled
from dooservice_protocol import JobState

from .backup_router import ConsoleBackupController
from .backup_sweeper import ConsoleBackupSweeper
from .dependencies import ConsoleDependencies
from .listener import ConsoleEventListener
from .policy_router import ConsolePolicyController
from .production_backup import ProductionConsoleBackup
from .repository import ConsolePullRequestRepository, ConsoleSessionRepository
from .router import ConsoleController


class ConsoleModule(Module):
    name = "console"
    orm_model_modules = (
        "dooservice_orchestrator.modules.console.models",
        "dooservice_orchestrator.modules.console.policy",
        "dooservice_orchestrator.modules.console.audit_models",
    )

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            ProjectDeleted: self.project_deleted,
            ProjectsReconciled: self.projects_reconciled,
            EnvironmentRemoved: self.environment_removed,
            EnvironmentsGone: self.environments_gone,
            JobChanged: self.job_changed,
        }

    async def on_startup(self, app: FastAPI) -> None:
        self.backups = ConsoleDependencies.build_console_backup(Ports.of(app))

    async def job_changed(self, event: JobChanged) -> None:
        """A production console may write as soon as the backup it opened with completes."""
        if self.backups is not None and event.status in (JobState.COMPLETED, JobState.FAILED):
            await self.backups.settled(event.job_id)

    async def project_deleted(self, event: ProjectDeleted) -> None:
        await ConsoleSessionRepository().forget_project(event.project_id)
        await ConsolePullRequestRepository().forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await ConsoleSessionRepository().forget_projects_except(event.existing)
        await ConsolePullRequestRepository().forget_projects_except(event.existing)

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await self.forget_environments(frozenset({event.environment_id}))

    async def environments_gone(self, event: EnvironmentsGone) -> None:
        await self.forget_environments(event.environment_ids)

    @staticmethod
    async def forget_environments(environment_ids: frozenset[str]) -> None:
        await ConsoleSessionRepository().forget_environments(environment_ids)
        await ConsolePullRequestRepository().forget_environments(environment_ids)

    def __init__(self) -> None:
        self.backups: ProductionConsoleBackup | None = None
        self.routers = (
            ConsoleController().router,
            ConsolePolicyController().router,
            ConsoleBackupController().router,
        )

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        ports = Ports.of(app)
        return (
            ConsoleEventListener(ports.get(JobTransport), ConsoleSessionRepository(), ConsolePullRequestRepository()),
            ConsoleBackupSweeper(ConsoleDependencies.build_console_backup(ports)),
        )
