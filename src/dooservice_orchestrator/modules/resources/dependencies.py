from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.resources.ports import WorkerPort

from .repository import UsageRepository
from .service import ProjectResources


class ResourcesDependencies:
    @staticmethod
    def provide_usage_repository() -> UsageRepository:
        return UsageRepository()

    @staticmethod
    def provide_resources(request: Request) -> ProjectResources:
        return ProjectResources(Ports.of(request.app).get(WorkerPort))


UsageRepositoryDep = Annotated[UsageRepository, Depends(ResourcesDependencies.provide_usage_repository)]
ProjectResourcesDep = Annotated[ProjectResources, Depends(ResourcesDependencies.provide_resources)]
