from __future__ import annotations

import uuid

from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.access.api import AccessServiceDep
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.projects.api import ProjectRepositoryDep

from .project_summaries import ProjectSummaries
from .schemas import ProjectSummaryResponse


class ProjectSummariesController:
    """The project list's production and last deployment of each project: environment state,
    so served here under the projects' path."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects", tags=["projects"])
        self.router.add_api_route(
            "/summaries", self.summaries, methods=["GET"], response_model=list[ProjectSummaryResponse]
        )

    async def summaries(
        self,
        request: Request,
        user_id: CurrentUserId,
        projects: ProjectRepositoryDep,
        access_service: AccessServiceDep,
        org_id: uuid.UUID,
    ) -> list[ProjectSummaryResponse]:
        roles = await access_service.roles_per_project(user_id)
        mappings = [mapping for mapping in await projects.list_for_projects(list(roles)) if mapping.org_id == org_id]
        names = await AgentRepository().agent_ids_of({mapping.agent_id for mapping in mappings})
        pairs = [(mapping, names[mapping.agent_id]) for mapping in mappings if mapping.agent_id in names]
        return await Ports.of(request.app).get(ProjectSummaries).of(pairs)
