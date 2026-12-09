from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.config import Config
from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.jobs.ports import SubmoduleReportsPort
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort

from .dependencies import AddonsDependencies
from .reports import SubmoduleReports
from .repository import ProjectRepoRepository, SubmoduleRepository
from .router import SubmodulesController


class AddonsModule(Module):
    name = "addons"
    provides = (CodeReadingPort, SubmoduleReportsPort)
    orm_model_modules = ("dooservice_orchestrator.modules.addons.models",)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {ProjectDeleted: self.project_deleted, ProjectsReconciled: self.projects_reconciled}

    async def project_deleted(self, event: ProjectDeleted) -> None:
        """Keys are forgotten too: their private halves no longer exist on any server."""
        await SubmoduleRepository.forget_project(event.project_id)
        await ProjectRepoRepository.forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await SubmoduleRepository.forget_projects_except(event.existing)
        await ProjectRepoRepository.forget_projects_except(event.existing)

    def __init__(self) -> None:
        self.routers = (SubmodulesController().router,)

    async def on_startup(self, app: FastAPI) -> None:
        Ports.of(app).provide(CodeReadingPort, CodeReadingAdapter(app))
        Ports.of(app).provide(SubmoduleReportsPort, SubmoduleReports())


class CodeReadingAdapter:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def for_branch(self, access: ProjectAccess, branch: str) -> dict:
        return await AddonsDependencies.build_code_reading(self.app, Ports.of(self.app).get(Config)).for_branch(
            access, branch
        )

    async def forget_environment(self, environment_id: str) -> None:
        await SubmoduleRepository.forget_environment(environment_id)
