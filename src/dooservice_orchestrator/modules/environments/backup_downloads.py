"""Download link for a backup kept as a dump and a file list.

Odoo restores a zip. A zip built in the last day is linked directly; otherwise the server
that made the backup is asked to build it, and the panel follows that job.
"""

from __future__ import annotations

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.nats_identity.api import CredentialService
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.storage.api import BackupExports, BackupStorage
from dooservice_orchestrator.modules.storage.constants import LINK_SECONDS
from dooservice_orchestrator.modules.storage.errors import NothingToExportError
from dooservice_protocol import AgentCapability
from dooservice_protocol.jobs import JobKind

from .schemas import BackupDownloadResponse


class ArchiveDownloads:
    def __init__(self, storage: BackupStorage, access: ProjectAccess) -> None:
        self.exports = BackupExports(storage)
        self.storage = storage
        self.access = access

    async def link(
        self,
        backup_id: str,
        agents: AgentRepository,
        dispatcher: JobDispatcher,
        transport: JobTransport,
        credentials: CredentialService,
    ) -> BackupDownloadResponse:
        org_id = self.access.mapping.org
        ready = await self.exports.link(org_id, backup_id, LINK_SECONDS)
        if ready:
            return BackupDownloadResponse(download_url=ready)
        if not (await agents.get(self.access.agent_pk)).can(AgentCapability.BACKUP_EXPORT):
            raise NothingToExportError(backup_id)
        copies = await self.storage.copies.stored_copies(backup_id, org_id)
        job_id = await dispatcher.dispatch(
            self.access.agent_pk,
            self.access.agent_id,
            str(JobKind.BACKUP_EXPORT),
            {"environment_id": copies[0].environment_id, "backup_id": backup_id},
            self.access.user_id,
        )
        return BackupDownloadResponse(
            preparing=True,
            job_id=job_id,
            nats_ws_url=transport.websocket_url(),
            nats_creds=credentials.for_browser(str(job_id)),
        )
