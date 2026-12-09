from __future__ import annotations

from datetime import datetime
from typing import Annotated
import uuid

from dooservice_kernel.http import Schema
from fastapi import APIRouter, Depends

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .audit_models import ConsoleChangeGrantModel
from .models import ConsoleSessionModel
from .production_backup import ProductionConsoleBackup

BackupAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_CONSOLE_PRODUCTION))]


class ConsoleBackupResponse(Schema):
    state: str
    ready_at: datetime | None

    @classmethod
    def of(cls, grant: ConsoleChangeGrantModel | None) -> ConsoleBackupResponse | None:
        return cls(state=grant.state, ready_at=grant.ready_at) if grant else None


class ConsoleBackupController:
    def __init__(self) -> None:
        self.router = APIRouter(
            prefix="/projects/{project_id}/environments/{environment_id}/console/{session_id}", tags=["console"]
        )
        self.router.add_api_route("/backup", self.show, methods=["GET"], response_model=ConsoleBackupResponse | None)

    async def show(self, session_id: uuid.UUID, access: BackupAccess) -> ConsoleBackupResponse | None:
        session = await ConsoleSessionModel.get_or_none(id=session_id)
        if session is None or session.project_id != access.project_id:
            return None
        return ConsoleBackupResponse.of(await ProductionConsoleBackup.current(session_id))
