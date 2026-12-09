from __future__ import annotations

from fastapi import APIRouter

from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrail, AuditTrailDep
from dooservice_orchestrator.modules.orgs.api import OrgAdminAccess, OrgMemberAccess
from dooservice_orchestrator.modules.orgs.domain import OrgAccess
from dooservice_orchestrator.modules.projects.api import ProjectRepositoryDep
from dooservice_orchestrator.modules.resources.api import UsageRepository

from .backups.placements import BackupPlacements
from .dependencies import BackupStorageDep
from .schemas import (
    BackupStorageResponse,
    CustomerStorageResponse,
    LocationResponse,
    PlatformDestinationResponse,
    SaveCustomerStorageRequest,
    StatusReply,
    VaultResponse,
)


class BackupStorageController:
    """Never returns the secret key, not even masked: it is never loaded into a response model."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/backup-storage", tags=["storage"])
        self.router.add_api_route("", self.show, methods=["GET"], response_model=BackupStorageResponse)
        self.router.add_api_route("", self.save, methods=["PUT"], response_model=CustomerStorageResponse)
        self.router.add_api_route("", self.forget, methods=["DELETE"], response_model=StatusReply)

    async def show(
        self, access: OrgMemberAccess, storage: BackupStorageDep, projects: ProjectRepositoryDep
    ) -> BackupStorageResponse:
        """Readable by any member: where backups are kept is not an administrator's secret."""
        own = await storage.customer_storage.find(access.org_id)
        names = {mapping.project_id: mapping.project_name for mapping in await projects.list_for_orgs([access.org_id])}
        projects_of = {
            str(row.environment_id): (str(row.project_id), names.get(row.project_id, ""))
            for row in await UsageRepository.readings(access.org_id)
            if row.project_id in names
        }
        locations, mine = await storage.locations(access.org_id, projects_of)
        placements = BackupPlacements(storage.destinations)
        held = await placements.held(access.org_id)
        areas = {entry.name: entry.area for entry in storage.destinations.configured()}
        vault = await placements.vault_of(access.org_id, await storage.copies.bytes_by_destination(access.org_id))
        return BackupStorageResponse(
            platform_destinations=[
                PlatformDestinationResponse(name=entry.name) for entry in storage.destinations.platform_destinations()
            ],
            own_storage=CustomerStorageResponse.of(own) if own else None,
            locations=[
                LocationResponse.of(location, areas.get(location.name, ""), self.newest(held, location.name))
                for location in locations
            ],
            own_location=LocationResponse.of(mine, "", self.newest(held, mine.name)) if mine else None,
            backup_gb=await storage.destinations.locations.backup_gb_for(access.org_id),
            vault=VaultResponse(**vault) if vault else None,
        )

    @staticmethod
    def newest(held: dict, name: str) -> str | None:
        newest = held.get(name, (0, None))[1]
        return newest.isoformat() if newest else None

    async def save(
        self, data: SaveCustomerStorageRequest, access: OrgAdminAccess, storage: BackupStorageDep, audit: AuditTrailDep
    ) -> CustomerStorageResponse:
        """Proves the credentials before storing them, so a failure shows under the field."""
        saved = await storage.save_customer_storage(
            access.org_id,
            str(data.endpoint).rstrip("/"),
            data.access_key,
            data.secret_key,
            data.bucket,
            data.region,
            access.user_id,
        )
        await self.record(audit, access, AuditAction.BACKUP_STORAGE_SAVED)
        return CustomerStorageResponse.of(saved)

    async def forget(self, access: OrgAdminAccess, storage: BackupStorageDep, audit: AuditTrailDep) -> StatusReply:
        """Stops new copies there. What the bucket already holds stays: it is theirs."""
        await storage.customer_storage.forget(access.org_id)
        await self.record(audit, access, AuditAction.BACKUP_STORAGE_REMOVED)
        return StatusReply()

    @staticmethod
    async def record(audit: AuditTrail, access: OrgAccess, action: AuditAction) -> None:
        await audit.record(
            Actor.user(access.user_id), action, Subject(SubjectKind.ORG, str(access.org_id)), AuditScope(access.org_id)
        )
