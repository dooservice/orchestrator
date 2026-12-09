from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.agents.errors import AgentNotFoundError
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.projects.api import ProjectGuard, ProjectRepositoryDep
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .capacity import AgentCapacity, Capacity
from .constants import USAGE_HISTORY_DAYS, WORKER_TIERS
from .dependencies import ProjectResourcesDep, UsageRepositoryDep
from .errors import EnvironmentNotInProjectError
from .models import UsageCurrentModel
from .schemas import (
    CapacityResponse,
    DatabaseHealthResponse,
    OrgProjectResponse,
    ProjectResourcesResponse,
    StorageResponse,
    UpdateWorkersRequest,
    UsageHistoryResponse,
    UsageSummaryResponse,
    WorkerTierResponse,
)

ResourcesReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.PROJECT_READ))]
ResourcesWriteAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.PROJECT_UPDATE))]


class ResourcesController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/resources", tags=["resources"])
        self.router.add_api_route(
            "/servers/{agent_pk}/storage", self.storage, methods=["GET"], response_model=StorageResponse
        )
        self.router.add_api_route(
            "/servers/{agent_pk}/capacity", self.capacity, methods=["GET"], response_model=CapacityResponse
        )
        self.router.add_api_route("/summary", self.summary, methods=["GET"], response_model=UsageSummaryResponse)
        self.router.add_api_route(
            "/projects/{project_id}",
            self.project,
            methods=["GET"],
            response_model=ProjectResourcesResponse,
        )
        self.router.add_api_route(
            "/projects/{project_id}/environments/{environment_id}/database-health",
            self.database_health,
            methods=["GET"],
            response_model=DatabaseHealthResponse,
        )
        self.router.add_api_route(
            "/projects/{project_id}/history",
            self.history,
            methods=["GET"],
            response_model=UsageHistoryResponse,
        )
        self.router.add_api_route(
            "/projects/{project_id}/workers",
            self.set_workers,
            methods=["PUT"],
            response_model=ProjectResourcesResponse,
        )

    async def capacity(
        self,
        agent_pk: uuid.UUID,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        agents: AgentRepositoryDep,
        org_id: uuid.UUID,
    ) -> CapacityResponse:
        """The same figure project creation is checked against."""
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        if not (await agents.get(agent_pk)).usable_by(access.org_id):
            raise AgentNotFoundError(str(agent_pk))
        return CapacityResponse.of(await AgentCapacity().of(agent_pk))

    async def storage(
        self,
        agent_pk: uuid.UUID,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        usage: UsageRepositoryDep,
        agents: AgentRepositoryDep,
        projects: ProjectRepositoryDep,
        org_id: uuid.UUID,
    ) -> StorageResponse:
        """Any member may see it. Another organization's server answers as missing, so membership cannot
        reveal which servers exist.
        """
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        agent = await agents.get(agent_pk)
        if agent.owner_org_id != access.org_id:
            raise AgentNotFoundError(str(agent_pk))
        mappings = await projects.list_for_orgs([access.org_id])
        names = {mapping.project_id: mapping.project_name for mapping in mappings}
        return StorageResponse.of(await usage.breakdown(agent.id, names))

    async def summary(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        usage: UsageRepositoryDep,
        agents: AgentRepositoryDep,
        projects: ProjectRepositoryDep,
        org_id: uuid.UUID,
    ) -> UsageSummaryResponse:
        """Any member may see it."""
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        mappings = await projects.list_for_orgs([access.org_id])
        counts = await usage.environments_per_project(access.org_id)
        running = [
            OrgProjectResponse(
                id=str(mapping.project_id),
                name=mapping.project_name,
                environments=counts.get(mapping.project_id, 0),
            )
            for mapping in sorted(mappings, key=lambda mapping: mapping.project_name)
        ]
        servers = len(await agents.list_dedicated_for_org(access.org_id))
        return UsageSummaryResponse.of(running, sum(counts.values()), servers)

    async def project(
        self,
        access: ResourcesReadAccess,
        resources: ProjectResourcesDep,
        usage: UsageRepositoryDep,
    ) -> ProjectResourcesResponse:
        return await self.described(access.project_id, resources, usage)

    async def history(
        self,
        access: ResourcesReadAccess,
        usage: UsageRepositoryDep,
        days: int = USAGE_HISTORY_DAYS,
    ) -> UsageHistoryResponse:
        window = max(1, min(days, 365))
        return UsageHistoryResponse.of(await usage.history(access.project_id, window), window)

    async def database_health(
        self,
        access: ResourcesReadAccess,
        transport: AppTransport,
        environment_id: uuid.UUID,
    ) -> DatabaseHealthResponse:
        """Computed on request rather than stored, and read-only: nothing is ever deleted from the database.

        Only for an environment of this project.
        """
        reading = await UsageCurrentModel.get_or_none(environment_id=environment_id)
        if reading is None or reading.project_id != access.project_id:
            raise EnvironmentNotInProjectError(str(environment_id))
        report = await transport.request_agent(
            access.agent_id,
            str(JobKind.QUERY_DB_HEALTH),
            {"environment_id": str(environment_id)},
            timeout=60,
        )
        return DatabaseHealthResponse.model_validate(report)

    async def set_workers(
        self,
        data: UpdateWorkersRequest,
        access: ResourcesWriteAccess,
        resources: ProjectResourcesDep,
        usage: UsageRepositoryDep,
    ) -> ProjectResourcesResponse:
        """Needs update rights rather than read: it restarts Odoo."""
        await resources.set_workers(access.project_id, data.production_workers, access.user_id)
        return await self.described(access.project_id, resources, usage)

    async def described(
        self, project_id: uuid.UUID, resources: ProjectResourcesDep, usage: UsageRepositoryDep
    ) -> ProjectResourcesResponse:
        configured = await resources.of(project_id)
        capacity = await resources.capacity_for(project_id)
        return ProjectResourcesResponse(
            project_id=str(project_id),
            production_workers=configured.production_workers,
            memory_gb=Capacity.memory_for(configured.production_workers),
            storage_gb=await usage.storage_gb(project_id),
            capacity=CapacityResponse.of(capacity),
            tiers=self.tiers(capacity, configured.production_workers),
        )

    @staticmethod
    def tiers(capacity: Capacity, running: int) -> list[WorkerTierResponse]:
        """Each tier says whether it fits, so the screen can disable it rather than fail on press."""
        return [
            WorkerTierResponse(
                workers=workers,
                memory_gb=Capacity.memory_for(workers),
                fits=workers >= running and capacity.fits(workers, replacing=running),
            )
            for workers in WORKER_TIERS
        ]
