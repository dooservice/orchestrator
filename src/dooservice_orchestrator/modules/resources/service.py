from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.projects.api import ProjectRepository

from .capacity import AgentCapacity, Capacity
from .constants import DEFAULT_WORKERS
from .domain import WorkerChangeTime
from .errors import ProjectResourcesNotFoundError, WorkersCannotDecreaseError
from .models import ProjectResourcesModel
from .ports import WorkerPort


class ProjectResources:
    def __init__(self, workers: WorkerPort | None = None, agents: AgentCapacity | None = None) -> None:
        """`workers` is optional so that reads need no transport."""
        self.workers = workers
        self.capacity = agents or AgentCapacity()
        self.projects = ProjectRepository()

    async def create(self, project_id: uuid.UUID, production_workers: int = DEFAULT_WORKERS) -> ProjectResourcesModel:
        """Called in the project's creation transaction: provisioning reads this row to size the container."""
        return await ProjectResourcesModel.create(project_id=project_id, production_workers=max(1, production_workers))

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await ProjectResourcesModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await ProjectResourcesModel.exclude(project_id__in=list(existing)).delete()

    async def of(self, project_id: uuid.UUID) -> ProjectResourcesModel:
        resources = await ProjectResourcesModel.get_or_none(project_id=project_id)
        if resources is None:
            raise ProjectResourcesNotFoundError(str(project_id))
        return resources

    async def capacity_for(self, project_id: uuid.UUID) -> Capacity:
        mapping = await self.projects.get(project_id)
        return await self.capacity.of(mapping.agent_id)

    async def set_workers(
        self,
        project_id: uuid.UUID,
        workers: int,
        changed_by: uuid.UUID | None = None,
        when: WorkerChangeTime = WorkerChangeTime.NOW,
    ) -> ProjectResourcesModel:
        """Now restarts Odoo at once, so it only grows: shrinking would strand live sessions. In the
        maintenance window it may also shrink, since nobody is working then. Either way it must fit the
        machine's memory, or the container would fail to start."""
        resources = await self.of(project_id)
        current = resources.production_workers
        if when is WorkerChangeTime.NOW and workers < current:
            raise WorkersCannotDecreaseError(current, workers)
        if workers > current:
            (await self.capacity_for(project_id)).check(workers, replacing=current)
        if when is WorkerChangeTime.MAINTENANCE:
            resources.pending_workers = workers if workers != current else None
        else:
            await self.applied(resources, workers)
        resources.updated_by = changed_by
        await resources.save()
        return resources

    async def apply_pending(self, resources: ProjectResourcesModel) -> None:
        """Checked against the machine again: room promised at night may have gone since."""
        workers = resources.pending_workers
        if workers is None:
            return
        if workers > resources.production_workers:
            (await self.capacity_for(resources.project_id)).check(workers, replacing=resources.production_workers)
        await self.applied(resources, workers)
        await resources.save()

    async def applied(self, resources: ProjectResourcesModel, workers: int) -> None:
        if workers != resources.production_workers and self.workers is not None:
            await self.workers.set_workers(resources.project_id, workers)
        resources.production_workers = workers
        resources.pending_workers = None
