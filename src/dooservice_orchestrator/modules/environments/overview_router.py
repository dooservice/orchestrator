from __future__ import annotations

from fastapi import APIRouter

from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.bus.api import AppQueries
from dooservice_orchestrator.modules.projects.api import ProjectResponse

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
        self, access: EnvReadAccess, queries: AppQueries, agents: AgentRepositoryDep
    ) -> ProjectOverviewResponse:
        mapping = access.mapping
        agent = await agents.get(access.agent_pk)
        return ProjectOverviewResponse(
            project=ProjectResponse.from_mapping(mapping, access.membership.role, access.membership.permissions),
            environments=await EnvironmentListing(queries, agents, EnvironmentSnapshots()).of(access),
            server=HostingServer(agent_pk=agent.id, online=agent.online, capabilities=agent.capabilities),
        )
