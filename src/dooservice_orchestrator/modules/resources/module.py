from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.events import Handler
from dooservice_kernel.periodic import Periodic
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.database.pruning import TablePruning
from dooservice_orchestrator.modules.agents.ports import UsagePort
from dooservice_orchestrator.modules.environments.events import EnvironmentsGone
from dooservice_orchestrator.modules.jobs.ports import CreationRoom
from dooservice_orchestrator.modules.orgs.events import OrgDeleted
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled
from dooservice_orchestrator.modules.projects.ports import ProjectResourcesPort

from .capacity import AgentCapacity, Reservations
from .constants import DAY_ROLLUP_SECONDS, WORKER_CHANGES_SECONDS
from .load import LoadDays
from .meter import UsageMeter
from .repository import UsageRepository
from .router import ResourcesController
from .service import ProjectResources
from .worker_changes import WorkerChanges


class ResourcesAdapter:
    def __init__(self, resources: ProjectResources, capacity: AgentCapacity | None = None) -> None:
        self.resources = resources
        self.capacity = capacity or AgentCapacity()

    async def create(self, project_id, production_workers: int) -> None:
        await self.resources.create(project_id, production_workers)

    async def claim_room(self, agent_pk, environment_id, workers: int) -> None:
        await self.capacity.claim(agent_pk, environment_id, workers)

    async def release_room(self, agent_pk, environment_id) -> None:
        await self.capacity.release(agent_pk, environment_id)

    async def room_belongs(self, environment_id, project_id) -> None:
        await self.capacity.reservations.belongs(environment_id, project_id)


class ResourcesModule(Module):
    name = "resources"
    provides = (
        UsagePort,
        ProjectResourcesPort,
        CreationRoom,
    )
    orm_model_modules = ("dooservice_orchestrator.modules.resources.models",)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            ProjectDeleted: self.project_deleted,
            ProjectsReconciled: self.projects_reconciled,
            OrgDeleted: self.org_deleted,
            EnvironmentsGone: self.environments_gone,
        }

    async def project_deleted(self, event: ProjectDeleted) -> None:
        await ProjectResources().forget_project(event.project_id)
        await UsageRepository().forget_project(event.project_id)
        await Reservations().forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await ProjectResources().forget_projects_except(event.existing)
        await UsageRepository().forget_projects_except(event.existing)

    async def org_deleted(self, event: OrgDeleted) -> None:
        await UsageRepository().forget_org(event.org_id)

    async def environments_gone(self, event: EnvironmentsGone) -> None:
        await UsageRepository().forget_history(event.environment_ids)

    def __init__(self) -> None:
        self.routers = (ResourcesController().router,)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (
            TablePruning("daily usage", UsageRepository().prune),
            TablePruning("hourly usage", UsageRepository().prune_hours),
            TablePruning("container restarts", UsageRepository().prune_restarts),
            Periodic("usage days", LoadDays.run, every=DAY_ROLLUP_SECONDS, first_after=DAY_ROLLUP_SECONDS),
            Periodic("worker changes", WorkerChanges(Ports.of(app)).run, every=WORKER_CHANGES_SECONDS, first_after=60),
        )

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        ports.provide(UsagePort, UsageMeter(UsageRepository(), ProjectRepository()))
        ports.provide(ProjectResourcesPort, ResourcesAdapter(ProjectResources()))
        ports.provide(CreationRoom, AgentCapacity())
