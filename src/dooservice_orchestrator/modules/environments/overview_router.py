from __future__ import annotations

from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.bus.api import AppQueries
from dooservice_orchestrator.modules.projects.api import ProjectResponse
from dooservice_orchestrator.modules.projects.ports import ProjectHoldPort

from .listing import EnvironmentListing
from .overview_schemas import HostingServer, ProjectOverviewResponse
from .router import EnvReadAccess
from .snapshots import EnvironmentSnapshots


class ProjectOverviewController:
    """A project's page in one answer instead of the project list, its environments and the whole fleet."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}", tags=["projects"])
        self.router.add_api_route("/overview", self.overview, methods=["GET"], response_model=ProjectOverviewResponse)

    async def overview(
        self, request: Request, access: EnvReadAccess, queries: AppQueries, agents: AgentRepositoryDep
    ) -> ProjectOverviewResponse:
        mapping = access.mapping
        stage = None
        if mapping.org_id is not None:
            stages = await Ports.of(request.app).get(ProjectHoldPort).stages_of(mapping.org_id, [mapping.project_id])
            stage = stages.get(mapping.project_id)
        agent = await agents.get(access.agent_pk)
        return ProjectOverviewResponse(
            project=ProjectResponse.from_mapping(mapping, access.membership.role, access.membership.permissions, stage),
            environments=await EnvironmentListing(queries, agents, EnvironmentSnapshots()).of(access),
            server=HostingServer(agent_pk=agent.id, online=agent.online, capabilities=agent.capabilities),
        )
