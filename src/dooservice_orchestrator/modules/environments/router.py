from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, Request

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentReleasesDep
from dooservice_orchestrator.modules.bus.api import AppQueries, AppTransport
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.nats_identity.api import CredentialService, CredentialServiceDep
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .actions import EnvironmentActions
from .dependencies import EnvironmentServiceDep
from .listing import EnvironmentListing
from .ownership import EnvironmentOwnership
from .schemas import (
    CloneEnvironmentRequest,
    EnvironmentListResponse,
    JobDispatched,
    LogsResponse,
    ProvisionEnvironmentRequest,
)
from .snapshots import EnvironmentSnapshots

owned = EnvironmentOwnership.require

EnvReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_READ))]
EnvLogsAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_LOGS))]
EnvCreateAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_CREATE))]
EnvOperateAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_OPERATE))]
EnvRebuildAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.ENVIRONMENT_OPERATE))]
EnvDeleteAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.ENVIRONMENT_DELETE))]
OwnedEnvRead = Annotated[ProjectAccess, Depends(owned(ProjectGuard.require(Permission.ENVIRONMENT_READ)))]
OwnedEnvLogs = Annotated[ProjectAccess, Depends(owned(ProjectGuard.require(Permission.ENVIRONMENT_LOGS)))]
OwnedEnvCreate = Annotated[ProjectAccess, Depends(owned(ProjectGuard.require(Permission.ENVIRONMENT_CREATE)))]
OwnedEnvOperate = Annotated[ProjectAccess, Depends(owned(ProjectGuard.require(Permission.ENVIRONMENT_OPERATE)))]
OwnedEnvRebuild = Annotated[
    ProjectAccess, Depends(owned(ProjectGuard.require_unlocked(Permission.ENVIRONMENT_OPERATE)))
]
OwnedEnvDelete = Annotated[ProjectAccess, Depends(owned(ProjectGuard.require_unlocked(Permission.ENVIRONMENT_DELETE)))]


class EnvironmentsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}/environments", tags=["environments"])
        self.router.add_api_route("", self.list_environments, methods=["GET"], response_model=EnvironmentListResponse)
        self.router.add_api_route("", self.provision, methods=["POST"], status_code=202, response_model=JobDispatched)
        self.router.add_api_route(
            "/{environment_id}/actions/clone",
            self.clone,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route(
            "/{environment_id}/actions/rebuild",
            self.rebuild,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route(
            "/{environment_id}/actions/start",
            self.start,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route(
            "/{environment_id}/actions/stop",
            self.stop,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route(
            "/{environment_id}/actions/restart",
            self.restart,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route("/{environment_id}/logs", self.logs, methods=["GET"], response_model=LogsResponse)
        self.router.add_api_route(
            "/{environment_id}",
            self.delete_environment,
            methods=["DELETE"],
            status_code=202,
            response_model=JobDispatched,
        )

    async def list_environments(
        self, access: EnvReadAccess, queries: AppQueries, live: bool = False
    ) -> EnvironmentListResponse:
        """Answered from what is kept when the server is away or slow, marked `stale` with `refreshed_at`;
        `live` insists on the server's own answer."""
        return await EnvironmentListing(queries, EnvironmentSnapshots()).of(access, live)

    async def provision(
        self,
        data: ProvisionEnvironmentRequest,
        access: EnvCreateAccess,
        service: EnvironmentServiceDep,
        transport: AppTransport,
        credentials: CredentialServiceDep,
        releases: AgentReleasesDep,
    ) -> JobDispatched:
        if data.odoo_version:
            releases.ensure_odoo(data.odoo_version)
        provisioned = await service.provision(access, data)
        return JobDispatched(
            job_id=provisioned.job_id,
            environment_id=provisioned.environment_id,
            nats_ws_url=transport.websocket_url(),
            nats_creds=credentials.for_browser(str(provisioned.job_id)),
        )

    async def clone(
        self,
        environment_id: str,
        data: CloneEnvironmentRequest,
        access: OwnedEnvCreate,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        cloned = await EnvironmentActions.of(request.app).clone(access, environment_id, data)
        return JobDispatched(
            job_id=cloned.job_id,
            environment_id=cloned.environment_id,
            nats_ws_url=transport.websocket_url(),
            nats_creds=credentials.for_browser(str(cloned.job_id)),
        )

    async def rebuild(
        self,
        environment_id: str,
        access: OwnedEnvRebuild,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).rebuild(access, environment_id)
        return self.dispatched(job_id, transport, credentials)

    async def start(
        self,
        environment_id: str,
        access: OwnedEnvOperate,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).start(access, environment_id)
        return self.dispatched(job_id, transport, credentials)

    async def stop(
        self,
        environment_id: str,
        access: OwnedEnvOperate,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).stop(access, environment_id)
        return self.dispatched(job_id, transport, credentials)

    async def restart(
        self,
        environment_id: str,
        access: OwnedEnvOperate,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).restart(access, environment_id)
        return self.dispatched(job_id, transport, credentials)

    @staticmethod
    def dispatched(job_id: uuid.UUID, transport: JobTransport, credentials: CredentialService) -> JobDispatched:
        """A job followed from the panel, never a call held open while the server works."""
        return JobDispatched(
            job_id=job_id, nats_ws_url=transport.websocket_url(), nats_creds=credentials.for_browser(str(job_id))
        )

    async def logs(
        self, environment_id: str, access: OwnedEnvLogs, queries: AppQueries, tail: int = 200
    ) -> LogsResponse:
        return LogsResponse.model_validate(await queries.logs(access.agent_id, environment_id, tail))

    async def delete_environment(
        self,
        environment_id: str,
        access: OwnedEnvDelete,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).delete(access, environment_id)
        return self.dispatched(job_id, transport, credentials)
