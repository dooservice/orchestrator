from __future__ import annotations

from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.nats_identity.api import AgentRequestsDep

from ..dependencies import BackupStorageDep
from ..errors import BackupNotYoursError
from ..schemas import AgentConfirmRequest, SignedUploadResponse, StatusReply
from .exports import BackupExports
from .filestore_router import AgentFilestoreController
from .filestore_schemas import AgentExportRequest


class AgentExportsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/agents/backup-storage", tags=["storage"])
        self.router.add_api_route("/exports", self.plan, methods=["POST"], response_model=SignedUploadResponse)
        self.router.add_api_route("/exports/complete", self.done, methods=["POST"], response_model=StatusReply)

    async def plan(
        self,
        data: AgentExportRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> SignedUploadResponse:
        org_id = await AgentFilestoreController.org_of(request, data.credential, requests, backup_id=data.backup_id)
        if not await storage.copies.belongs_to(data.backup_id, org_id):
            raise BackupNotYoursError(data.backup_id)
        return SignedUploadResponse.model_validate(
            await BackupExports(storage).plan(org_id, data.backup_id, data.file_size)
        )

    async def done(
        self,
        data: AgentConfirmRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> StatusReply:
        org_id = await AgentFilestoreController.org_of(request, data.credential, requests, backup_id=data.backup_id)
        if not await storage.copies.belongs_to(data.backup_id, org_id):
            raise BackupNotYoursError(data.backup_id)
        parts = [part.model_dump() for part in data.parts]
        await BackupExports(storage).confirm(org_id, data.backup_id, data.upload_id, parts)
        return StatusReply()
