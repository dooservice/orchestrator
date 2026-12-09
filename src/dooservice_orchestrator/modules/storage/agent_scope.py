"""Which backups an agent may act on: those of environments whose project is placed on it.

An environment belongs to the project it was first reported under, not the latest: an
agent writes its own readings and could report another's environment under its own
project now, but not before that environment existed. An environment never reported is
let through, since a server backs up a new environment before any reading of it arrives.

Deleting is let through too for an environment whose project no longer exists anywhere:
its server keeps the backups it took and removes their copies as their time runs out, and
no other server can hold that project any more. Refusing left every copy of a deleted
project stored for ever, asked for again every hour.
"""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.resources.api import UsageRepository

from .errors import BackupNotYoursError, EnvironmentNotOnThisServerError
from .models import BackupCopyModel


class AgentScope:
    def __init__(self, agent: Agent) -> None:
        self.agent = agent

    @staticmethod
    async def project_of(environment_id: str) -> uuid.UUID | None:
        return await UsageRepository.first_project_of(environment_id)

    async def holds_environment(self, environment_id: str, deleting: bool = False) -> bool:
        project_id = await self.project_of(environment_id)
        if project_id is None:
            return True
        projects = ProjectRepository()
        if deleting and await projects.find(project_id) is None:
            return True
        return await projects.runs_on(project_id, self.agent.id)

    async def holds_backup(self, backup_id: str, deleting: bool = False) -> bool:
        environments = set(await BackupCopyModel.filter(backup_id=backup_id).values_list("environment_id", flat=True))
        for environment_id in environments:
            if not await self.holds_environment(str(environment_id), deleting):
                return False
        return True

    async def ensure(self, environment_id: str = "", backup_id: str = "", deleting: bool = False) -> None:
        if environment_id and not await self.holds_environment(environment_id, deleting):
            raise EnvironmentNotOnThisServerError(environment_id)
        if backup_id and not await self.holds_backup(backup_id, deleting):
            raise BackupNotYoursError(backup_id)
