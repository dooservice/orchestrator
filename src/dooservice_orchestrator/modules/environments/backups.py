"""An environment's backups as the panel lists them, and the links to download and upload one.

The server keeps the backups and answers with all of them; they are paged here, newest
first, each with where its copies are kept off the server. Links are signed here because
the agent holds no storage credentials.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_kernel.paging import PageCursor

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.audit.api import ProjectActions
from dooservice_orchestrator.modules.audit.domain import AuditAction, Subject, SubjectKind
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.nats_identity.api import CredentialService
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.storage.api import (
    BackupCopyRepository,
    BackupExports,
    BackupPlacements,
    BackupStorage,
    UnsealedDownloads,
)
from dooservice_orchestrator.modules.storage.constants import LINK_SECONDS
from dooservice_orchestrator.modules.storage.errors import BackupNotFoundError, BackupsStayOnTheServerError
from dooservice_protocol import AgentCapability, BackupsReply, ListedBackup

from .backup_downloads import ArchiveDownloads
from .constants import AGENT_UNREACHABLE, UNDATED
from .schemas import (
    BackupCopyResponse,
    BackupDownloadResponse,
    BackupPageResponse,
    BackupResponse,
    MultipartUploadResponse,
    RestoreCheckResponse,
)


class EnvironmentBackups:
    def __init__(
        self,
        queries: AgentQueries,
        storage: BackupStorage,
        agents: AgentRepository,
        unsealed: UnsealedDownloads,
        audit: ProjectActions,
    ) -> None:
        self.queries = queries
        self.storage = storage
        self.agents = agents
        self.unsealed = unsealed
        self.audit = audit

    async def page(
        self, access: ProjectAccess, environment_id: str, before: str | None, limit: int
    ) -> BackupPageResponse:
        cursor = PageCursor.after(before)
        unavailable = False
        try:
            reply = await self.queries.backups(access.agent_id, environment_id)
        except AGENT_UNREACHABLE:
            reply, unavailable = BackupsReply(), True
        newest_first = sorted(reply.backups, key=lambda backup: (self.moment(backup), str(backup.id)), reverse=True)
        after = [each for each in newest_first if cursor is None or cursor.precedes(self.moment(each), str(each.id))]
        shown = after[:limit]
        placements = BackupPlacements(self.storage.destinations)
        copies = await placements.of(access.mapping.org, environment_id)
        last_check = await placements.last_check(environment_id)
        last = shown[-1] if len(after) > limit else None
        return BackupPageResponse(
            items=[self.described(backup, copies.get(str(backup.id), [])) for backup in shown],
            next_before=PageCursor(moment=self.moment(last), key=str(last.id)).encoded() if last else None,
            last_check=RestoreCheckResponse.model_validate(last_check) if last_check else None,
            origins=(await self.agents.get(access.agent_pk)).can(AgentCapability.BACKUP_ORIGIN),
            unavailable=unavailable,
        )

    @staticmethod
    def moment(backup: ListedBackup) -> datetime:
        """When it was taken; one an agent did not date sorts last."""
        try:
            taken = datetime.fromisoformat(backup.created_at)
        except ValueError:
            return UNDATED
        return taken if taken.tzinfo else taken.replace(tzinfo=UTC)

    @staticmethod
    def described(backup: ListedBackup, copies: list[dict]) -> BackupResponse:
        described = BackupResponse.model_validate(backup)
        described.copies = [BackupCopyResponse.model_validate(copy) for copy in copies]
        return described

    async def download(
        self,
        access: ProjectAccess,
        backup_id: str,
        dispatcher: JobDispatcher,
        transport: JobTransport,
        credentials: CredentialService,
    ) -> BackupDownloadResponse:
        """Only backups of this project: a member of one project cannot reach another's by naming its backup.
        Recorded once a link is handed out; an export still being prepared is not one yet.
        """
        owner = await BackupCopyRepository.project_of(backup_id, access.mapping.org)
        if owner is not None and owner != access.project_id:
            raise BackupNotFoundError(backup_id)
        if await BackupExports(self.storage).kept_as_archive(access.mapping.org, backup_id):
            archive = ArchiveDownloads(self.storage, access)
            issued = await archive.link(backup_id, self.agents, dispatcher, transport, credentials)
        else:
            found = await self.storage.download(access.mapping.org, backup_id, expires_in=LINK_SECONDS)
            url = self.unsealed.link(access.mapping.org, backup_id) if found.seal_key else found.url
            issued = BackupDownloadResponse(download_url=url)
        if issued.download_url:
            await self.audit.record(access, AuditAction.BACKUP_DOWNLOAD_ISSUED, Subject(SubjectKind.BACKUP, backup_id))
        return issued

    async def upload(
        self, access: ProjectAccess, environment_id: str, environment_name: str, file_size: int
    ) -> MultipartUploadResponse:
        """The environment name is part of the object key: a wrong one files the backup under another
        environment."""
        backup_id = uuid.uuid4()
        filename = f"{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}-uploaded.zip"
        plans = await self.storage.plan_upload(
            access.mapping.org,
            str(backup_id),
            environment_id,
            access.mapping.project_name,
            environment_name,
            filename,
            file_size,
        )
        if not plans:
            raise BackupsStayOnTheServerError()
        first = plans[0]
        return MultipartUploadResponse(
            backup_id=backup_id,
            object_key=first["object_key"],
            upload_id=first["upload_id"],
            part_urls=first["part_urls"],
            part_size=first["part_size"],
            destination=first["destination"],
        )
