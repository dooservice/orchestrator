from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .actions import EnvironmentActions
from .dependencies import DeploymentHistoryDep
from .ownership import EnvironmentOwnership
from .schemas import CommitsBetweenResponse, DeploymentListResponse, JobDispatched, RollbackRequest

DeploymentReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.DEPLOYMENT_READ))]
DeploymentRollbackAccess = Annotated[
    ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.DEPLOYMENT_ROLLBACK))
]
OwnedDeploymentRead = Annotated[
    ProjectAccess, Depends(EnvironmentOwnership.require(ProjectGuard.require(Permission.DEPLOYMENT_READ)))
]


class DeploymentsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}/deployments", tags=["deployments"])
        self.router.add_api_route("", self.list_deployments, methods=["GET"], response_model=DeploymentListResponse)
        self.router.add_api_route(
            "/commits", self.commits_between, methods=["GET"], response_model=CommitsBetweenResponse
        )
        self.router.add_api_route(
            "/actions/rollback", self.rollback, methods=["POST"], status_code=202, response_model=JobDispatched
        )

    async def list_deployments(
        self, environment_id: str, access: OwnedDeploymentRead, history: DeploymentHistoryDep
    ) -> DeploymentListResponse:
        return await history.of(access, environment_id)

    async def commits_between(
        self, environment_id: str, base: str, head: str, access: OwnedDeploymentRead, history: DeploymentHistoryDep
    ) -> CommitsBetweenResponse:
        return await history.commits_between(access, base, head)

    async def rollback(
        self,
        data: RollbackRequest,
        access: DeploymentRollbackAccess,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        await EnvironmentOwnership.check(access, data.environment_id, transport)
        job_id = await EnvironmentActions.of(request.app).rollback(access, data.environment_id, data.revision)
        return JobDispatched(
            job_id=job_id, nats_ws_url=transport.websocket_url(), nats_creds=credentials.for_browser(str(job_id))
        )
