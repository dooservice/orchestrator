"""Bringing an environment's submodules to what its branch declares, for callers outside the panel."""

from __future__ import annotations

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .dependencies import AddonsDependencies
from .updates import SubmoduleUpdates


class SubmoduleSync:
    """The panel's synchronization: refused while a deployment or another one runs there."""

    def __init__(self, app: FastAPI) -> None:
        service = AddonsDependencies.build_submodule_service(app, Ports.of(app).get(Config))
        self.updates = SubmoduleUpdates(service, JobRepository())

    async def run(self, access: ProjectAccess, environment_id: str) -> str:
        await self.updates.ensure_free(access, environment_id)
        return await self.updates.service.sync(access, environment_id)
