from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.access.api import AccessServiceDep
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.access.errors import PermissionDeniedError, ProjectNotFoundError
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.orgs.errors import OrganizationNotFoundError

from .dependencies import JobRepositoryDep
from .errors import JobNotFoundError
from .ports import EnvironmentProjectsDep, JobAgentsDep
from .schemas import JobResponse


class JobsController:
    """Read only: every job starts from the route of its own action, which checks who may do it."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/jobs", tags=["jobs"])
        self.router.add_api_route("", self.open_jobs, methods=["GET"], response_model=list[JobResponse])
        self.router.add_api_route("/{job_id}", self.get_job, methods=["GET"], response_model=JobResponse)

    async def open_jobs(
        self, user_id: CurrentUserId, jobs: JobRepositoryDep, agents: JobAgentsDep
    ) -> list[JobResponse]:
        listed = await jobs.open_for(user_id)
        names: dict[uuid.UUID, str] = {}
        for job in listed:
            if job.agent_id not in names:
                agent = await agents.get(job.agent_id)
                names[job.agent_id] = agent.name or agent.agent_id
        return [JobResponse.from_job(job, names[job.agent_id]) for job in listed]

    async def get_job(
        self,
        job_id: uuid.UUID,
        user_id: CurrentUserId,
        jobs: JobRepositoryDep,
        agents: JobAgentsDep,
        orgs: OrgServiceDep,
        access: AccessServiceDep,
        environments: EnvironmentProjectsDep,
    ) -> JobResponse:
        """Readable by its sender, by whoever may read its project, or, with no environment,
        by members of the server's organization. Anybody else is told it does not exist."""
        job = await jobs.get(job_id)
        if job.user_id == user_id:
            return JobResponse.from_job(job)
        project_id = await environments.project_of(job.environment_id)
        try:
            if project_id is not None:
                await access.resolve(project_id, user_id, Permission.PROJECT_READ)
                return JobResponse.from_job(job)
            agent = await agents.get(job.agent_id)
            if agent.owner_org_id is None:
                raise JobNotFoundError(str(job_id))
            await orgs.resolve(agent.owner_org_id, user_id, OrgRole.VIEWER)
        except (OrganizationNotFoundError, ProjectNotFoundError, PermissionDeniedError) as outsider:
            raise JobNotFoundError(str(job_id)) from outsider
        return JobResponse.from_job(job)
