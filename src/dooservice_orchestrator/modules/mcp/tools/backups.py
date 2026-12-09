from __future__ import annotations

from typing import Any
import uuid

from dooservice_kernel.validated import Description
from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.audit.api import ProjectActions
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.environments.api import EnvironmentActions, EnvironmentBackups
from dooservice_orchestrator.modules.storage.api import BackupStorage, UnsealedDownloads
from dooservice_protocol import BackupType
from dooservice_protocol.jobs import JobKind

from ..access import ToolAccess
from ..constants import MAX_BACKUPS
from ..domain import GrantLevel
from .hints import READS, WORKS

#: What a listed backup says; never where to download it, which only a person does on the panel.
BACKUP_FIELDS = (
    "id",
    "backup_type",
    "filename",
    "size_bytes",
    "description",
    "status",
    "source",
    "created_at",
    "on_server",
)


class BackupTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.list_backups,
            name="list_backups",
            title="List an environment's backups",
            description=(
                f"List an environment's backups, newest first, at most {MAX_BACKUPS}: when, which kind, "
                f"how large, whether they worked. Downloading or restoring one is done by a person on the "
                f"panel."
            ),
            annotations=READS,
        )
        server.add_tool(
            self.create_backup,
            name="create_backup",
            title="Back up an environment",
            description=(
                "Take a new full backup of any environment, production included: it changes nothing in "
                "the environment. Call follow_job with job_id until its state is final."
            ),
            annotations=WORKS,
        )

    async def list_backups(self, project_id: uuid.UUID, environment_id: uuid.UUID, limit: int = 20) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.BACKUP_READ)
        await self.access.environment(access, str(environment_id))
        ports = self.access.ports
        backups = EnvironmentBackups(
            AgentQueries(self.access.transport),
            ports.get(BackupStorage),
            AgentRepository(),
            ports.get(UnsealedDownloads),
            ProjectActions(ports.get(AuditTrail)),
        )
        page = await backups.page(access, str(environment_id), None, max(1, min(limit, MAX_BACKUPS)))
        await self.access.record(grant, access, "list_backups", str(environment_id))
        return {
            "backups": [item.model_dump(mode="json", include=set(BACKUP_FIELDS)) for item in page.items],
            "unavailable": page.unavailable,
        }

    async def create_backup(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, description: Description = ""
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.BACKUP_CREATE, GrantLevel.WORK)
        target = str(environment_id)
        await self.access.environment(access, target)
        await self.access.admit_job(grant)
        job_id = await EnvironmentActions.of(self.access.app).create_backup(
            access, target, BackupType.FULL, description or f"Asked by {grant.client_name}"
        )
        await self.access.jobs.add(job_id, grant, str(JobKind.BACKUP_CREATE), target)
        await self.access.record(grant, access, "create_backup", target)
        return {"job_id": str(job_id), "environment_id": target}
