"""Routes an agent calls to move a backup; the agent holds no storage credentials.

Over HTTP and authenticated like every agent route (`AgentRequests`), so an unattended
scheduled backup can always ask where to put a file.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.nats_identity.api import AgentRequestsDep

from .agent_scope import AgentScope
from .dependencies import BackupStorageDep
from .errors import BackupNotYoursError, StorageNotConfiguredError
from .exports.exports import BackupExports
from .schemas import (
    AgentAbortRequest,
    AgentConfirmRequest,
    AgentDownloadRequest,
    AgentDownloadResponse,
    AgentUploadPlanRequest,
    AgentUploadPlanResponse,
    SignedUploadResponse,
    StatusReply,
)


class AgentBackupStorageController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/agents/backup-storage", tags=["storage"])
        self.router.add_api_route(
            "/uploads", self.plan_upload, methods=["POST"], response_model=AgentUploadPlanResponse
        )
        self.router.add_api_route("/uploads/complete", self.confirm, methods=["POST"], response_model=StatusReply)
        self.router.add_api_route("/uploads/abort", self.abort, methods=["POST"], response_model=StatusReply)
        self.router.add_api_route("/downloads", self.download, methods=["POST"], response_model=AgentDownloadResponse)
        self.router.add_api_route("/deletions", self.forget, methods=["POST"], response_model=StatusReply)

    @staticmethod
    async def org_of(
        request: Request,
        credential: str,
        requests: AgentRequestsDep,
        environment_id: str = "",
        backup_id: str = "",
        deleting: bool = False,
    ) -> uuid.UUID | None:
        """The asking agent's organization; refuses another server's environment or backup (`AgentScope`).

        An unclaimed agent gets no organization, not an error: it keeps its backups on its own
        disk until somebody enrols it.
        """
        agent = await requests.agent_of(request, credential)
        if agent is None or agent.owner_org_id is None:
            return None
        await AgentScope(agent).ensure(environment_id, backup_id, deleting)
        return agent.owner_org_id

    async def plan_upload(
        self,
        data: AgentUploadPlanRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentUploadPlanResponse:
        org_id = await self.org_of(request, data.credential, requests, environment_id=data.environment_id)
        if org_id is None:
            return AgentUploadPlanResponse(uploads=[])
        uploads = await storage.plan_upload(
            org_id,
            data.backup_id,
            data.environment_id,
            data.project_name,
            data.environment_name,
            data.filename,
            data.file_size,
            data.sha256,
            data.vault,
        )
        return AgentUploadPlanResponse(uploads=[SignedUploadResponse.model_validate(each) for each in uploads])

    async def confirm(
        self,
        data: AgentConfirmRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> StatusReply:
        org_id = await self.org_of(request, data.credential, requests, backup_id=data.backup_id)
        if org_id is None:
            raise StorageNotConfiguredError()
        await storage.confirm_upload(
            org_id,
            data.backup_id,
            data.destination,
            data.upload_id,
            [part.model_dump() for part in data.parts],
            data.size_bytes,
        )
        return StatusReply()

    async def abort(
        self,
        data: AgentAbortRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> StatusReply:
        org_id = await self.org_of(request, data.credential, requests, backup_id=data.backup_id)
        if org_id is not None:
            await storage.abandon_upload(org_id, data.backup_id, data.destination, data.upload_id)
        return StatusReply()

    async def download(
        self,
        data: AgentDownloadRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentDownloadResponse:
        org_id = await self.org_of(request, data.credential, requests, backup_id=data.backup_id)
        if org_id is None:
            raise StorageNotConfiguredError()
        found = await storage.download(org_id, data.backup_id, origin=data.origin)
        return AgentDownloadResponse(
            download_url=found.url, seal_key=found.seal_key, object_key=found.object_key, sha256=found.sha256
        )

    async def forget(
        self,
        data: AgentDownloadRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> StatusReply:
        """Remove every copy of a backup the agent is deleting on its side.

        A backup filed under another organization is refused; without that check an id would be
        all that separates one customer from another's backups.
        """
        org_id = await self.org_of(request, data.credential, requests, backup_id=data.backup_id, deleting=True)
        if org_id is None:
            return StatusReply()
        if not await storage.copies.belongs_to(data.backup_id, org_id):
            raise BackupNotYoursError(data.backup_id)
        await BackupExports(storage).forget(org_id, data.backup_id)
        await storage.forget_backup(org_id, data.backup_id)
        return StatusReply()
