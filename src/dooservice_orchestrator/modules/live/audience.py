from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.environments.api import EnvironmentSnapshots
from dooservice_orchestrator.modules.projects.api import ProjectRepository


class NoticeAudience:
    """Which organizations may hear about a thing: the one owning the server, and the one owning
    the project, which can differ when a project runs on a server another organization brought."""

    async def owner_of_server(self, agent_pk: uuid.UUID) -> uuid.UUID | None:
        agent = await AgentRepository().find(agent_pk)
        return agent.owner_org_id if agent else None

    async def owner_of_project(self, project_id: uuid.UUID) -> uuid.UUID | None:
        project = await ProjectRepository().find(project_id)
        return project.org_id if project else None

    async def project_of(self, environment_id: str) -> uuid.UUID | None:
        return await EnvironmentSnapshots().project_of(environment_id) if environment_id else None

    async def of_job(self, agent_pk: uuid.UUID, environment_id: str) -> set[uuid.UUID]:
        project_id = await self.project_of(environment_id)
        owners = {await self.owner_of_server(agent_pk)}
        if project_id is not None:
            owners.add(await self.owner_of_project(project_id))
        return {owner for owner in owners if owner is not None}
