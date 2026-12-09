from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.audit.api import ProjectActionsDep
from dooservice_orchestrator.modules.audit.domain import AuditAction, Subject, SubjectKind
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcherDep
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import UsageRepositoryDep
from dooservice_orchestrator.modules.storage.api import BackupStorageDep
from dooservice_protocol.jobs import JobKind

from .actions import EnvironmentActions
from .constants import BACKUP_MAX_PAGE, BACKUP_PAGE
from .dependencies import EnvironmentBackupsDep
from .ownership import EnvironmentOwnership
from .schemas import (
    BackupDownloadResponse,
    BackupPageResponse,
    CompleteMultipartRequest,
    CreateBackupRequest,
    JobDispatched,
    MultipartUploadResponse,
    MultipartUrlRequest,
    RestoreBackupRequest,
)

BackupReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.BACKUP_READ))]
BackupCreateAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.BACKUP_CREATE))]
BackupDownloadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.BACKUP_DOWNLOAD))]
BackupRestoreAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.BACKUP_RESTORE))]
OwnedBackupRead = Annotated[
    ProjectAccess, Depends(EnvironmentOwnership.require(ProjectGuard.require(Permission.BACKUP_READ)))
]


class BackupsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}/backups", tags=["backups"])
        self.router.add_api_route("", self.list_backups, methods=["GET"], response_model=BackupPageResponse)
        self.router.add_api_route(
            "", self.create_backup, methods=["POST"], status_code=202, response_model=JobDispatched
        )
        self.router.add_api_route(
            "/{backup_id}/download-url", self.download_url, methods=["GET"], response_model=BackupDownloadResponse
        )
        self.router.add_api_route(
            "/multipart-url", self.multipart_url, methods=["POST"], response_model=MultipartUploadResponse
        )
        self.router.add_api_route(
            "/multipart-complete",
            self.multipart_complete,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )
        self.router.add_api_route(
            "/{backup_id}/actions/restore",
            self.restore_backup,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )

    async def list_backups(
        self,
        environment_id: str,
        access: OwnedBackupRead,
        backups: EnvironmentBackupsDep,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=BACKUP_MAX_PAGE)] = BACKUP_PAGE,
    ) -> BackupPageResponse:
        return await backups.page(access, environment_id, before, limit)

    async def create_backup(
        self,
        data: CreateBackupRequest,
        access: BackupCreateAccess,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        await EnvironmentOwnership.check(access, data.environment_id, transport)
        job_id = await EnvironmentActions.of(request.app).create_backup(
            access, data.environment_id, data.backup_type, data.description
        )
        return JobDispatched(
            job_id=job_id, nats_ws_url=transport.websocket_url(), nats_creds=credentials.for_browser(str(job_id))
        )

    async def download_url(
        self,
        backup_id: str,
        access: BackupDownloadAccess,
        backups: EnvironmentBackupsDep,
        dispatcher: JobDispatcherDep,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> BackupDownloadResponse:
        return await backups.download(access, backup_id, dispatcher, transport, credentials)

    async def multipart_url(
        self,
        data: MultipartUrlRequest,
        access: BackupCreateAccess,
        backups: EnvironmentBackupsDep,
        usage: UsageRepositoryDep,
        transport: AppTransport,
    ) -> MultipartUploadResponse:
        """`environment_name`, when omitted, is taken from the last usage reading."""
        await EnvironmentOwnership.check(access, data.environment_id, transport)
        environment_name = data.environment_name or await usage.environment_name(data.environment_id)
        return await backups.upload(access, data.environment_id, environment_name, data.file_size)

    async def multipart_complete(
        self,
        data: CompleteMultipartRequest,
        access: BackupCreateAccess,
        dispatcher: JobDispatcherDep,
        transport: AppTransport,
        credentials: CredentialServiceDep,
        storage: BackupStorageDep,
        audit: ProjectActionsDep,
    ) -> JobDispatched:
        """The upload is closed before the agent files it, so no row claims an object that does not exist."""
        await EnvironmentOwnership.check(access, data.environment_id, transport)
        await storage.confirm_upload(
            access.mapping.org,
            data.backup_id,
            data.destination,
            data.upload_id,
            [part.model_dump() for part in data.parts],
            data.file_size,
        )
        job_id = await dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.BACKUP_MULTIPART_COMPLETE),
            {
                "environment_id": data.environment_id,
                "object_key": data.object_key,
                "upload_id": data.upload_id,
                "parts": [part.model_dump() for part in data.parts],
                "file_size": data.file_size,
                "description": data.description,
                "backup_id": data.backup_id,
            },
            access.user_id,
        )
        await audit.record(
            access,
            AuditAction.BACKUP_UPLOADED,
            Subject(SubjectKind.BACKUP, data.backup_id),
            {"environment_id": data.environment_id, "bytes": data.file_size},
        )
        return JobDispatched(
            job_id=job_id, nats_ws_url=transport.websocket_url(), nats_creds=credentials.for_browser(str(job_id))
        )

    async def restore_backup(
        self,
        backup_id: str,
        data: RestoreBackupRequest,
        access: BackupRestoreAccess,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        await EnvironmentOwnership.check(access, data.environment_id, transport)
        job_id = await EnvironmentActions.of(request.app).restore(access, data.environment_id, backup_id, data.origin)
        return JobDispatched(
            job_id=job_id, nats_ws_url=transport.websocket_url(), nats_creds=credentials.for_browser(str(job_id))
        )
