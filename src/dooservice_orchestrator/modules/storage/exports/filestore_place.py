"""Whose filestore folder a server names.

The folder is built from the project and environment names the server sends, and the
server belongs to a customer. Being allowed one environment must not open another's
folder by naming it, so the names are checked against what the orchestrator knows.
"""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.resources.api import UsageRepository

from ..errors import EnvironmentNotOnThisServerError
from ..models import BackupCopyModel
from .filestore_schemas import AgentFilestoreRequest


class FilestorePlace:
    def __init__(self, org_id: uuid.UUID, data: AgentFilestoreRequest) -> None:
        self.data = data
        self.prefix = f"{org_id}/{data.project_name}/{data.environment_name}/"
        self.org_id = org_id

    async def ensure(self) -> None:
        if not await self.belongs():
            raise EnvironmentNotOnThisServerError(self.data.environment_id)

    async def belongs(self) -> bool:
        """Its own copies say so, or else its last reading. An environment with neither, as
        a new one on its first backup, may take a folder that is nobody else's."""
        if not self.plain(self.data.project_name) or not self.plain(self.data.environment_name):
            return False
        copies = BackupCopyModel.filter(org_id=self.org_id, object_key__startswith=self.prefix)
        if await copies.filter(environment_id=self.data.environment_id).exists():
            return True
        reported = await UsageRepository.reported_as(self.data.environment_id)
        project = await ProjectRepository().find(reported[0]) if reported else None
        if reported and project:
            return (project.project_name, reported[1]) == (self.data.project_name, self.data.environment_name)
        return not await copies.exclude(environment_id=self.data.environment_id).exists()

    @staticmethod
    def plain(name: str) -> bool:
        return bool(name) and "/" not in name and "\\" not in name and name not in (".", "..")
