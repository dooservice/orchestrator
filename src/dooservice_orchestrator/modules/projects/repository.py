from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.access.errors import ProjectNotFoundError

from .domain import ProjectAgent, ProjectId
from .models import ProjectAgentModel


class ProjectRepository:
    async def register(
        self,
        project_id: ProjectId,
        agent_id: uuid.UUID,
        user_id: uuid.UUID,
        org_id: uuid.UUID,
        project_name: str,
        odoo_version: str,
        region: str,
        has_repository: bool,
        repo_full_name: str | None,
    ) -> ProjectAgent:
        result = await ProjectAgentModel.update_or_create(
            project_id=project_id,
            defaults={
                "agent_id": agent_id,
                "project_name": project_name,
                "odoo_version": odoo_version,
                "region": region,
                "has_repository": has_repository,
                "repo_full_name": repo_full_name,
                "user_id": user_id,
                "org_id": org_id,
            },
        )
        return result[0].to_struct()

    async def get(self, project_id: ProjectId) -> ProjectAgent:
        model = await ProjectAgentModel.get_or_none(project_id=project_id)
        if model is None:
            raise ProjectNotFoundError(str(project_id))
        return model.to_struct()

    async def list_all(self) -> list[ProjectAgent]:
        models = await ProjectAgentModel.all()
        return [model.to_struct() for model in models]

    async def find(self, project_id: ProjectId) -> ProjectAgent | None:
        model = await ProjectAgentModel.get_or_none(project_id=project_id)
        return model.to_struct() if model else None

    async def list_for_orgs(self, org_ids: list[uuid.UUID]) -> list[ProjectAgent]:
        if not org_ids:
            return []
        models = await ProjectAgentModel.filter(org_id__in=org_ids).all()
        return [model.to_struct() for model in models]

    async def list_for_projects(self, project_ids: list[ProjectId]) -> list[ProjectAgent]:
        if not project_ids:
            return []
        models = await ProjectAgentModel.filter(project_id__in=project_ids).all()
        return [model.to_struct() for model in models]

    async def list_for_agent(self, agent_pk: uuid.UUID) -> list[ProjectAgent]:
        models = await ProjectAgentModel.filter(agent_id=agent_pk).all()
        return [model.to_struct() for model in models]

    async def runs_on(self, project_id: ProjectId, agent_pk: uuid.UUID) -> bool:
        return await ProjectAgentModel.filter(project_id=project_id, agent_id=agent_pk).exists()

    async def count_for_org(self, org_id: uuid.UUID) -> int:
        return await ProjectAgentModel.filter(org_id=org_id).count()

    async def ids_for_org(self, org_id: uuid.UUID) -> list[uuid.UUID]:
        projects = await ProjectAgentModel.filter(org_id=org_id).order_by("created_at").only("project_id", "created_at")
        return [project.project_id for project in projects]

    async def name_exists(self, project_name: str) -> bool:
        """Platform-wide, across organizations: every name is a host under the one platform domain."""
        return await ProjectAgentModel.filter(project_name=project_name).exists()

    async def set_lock(self, project_id: ProjectId, locked: bool) -> None:
        await ProjectAgentModel.filter(project_id=project_id).update(locked=locked)

    async def delete(self, project_id: ProjectId) -> None:
        await ProjectAgentModel.filter(project_id=project_id).delete()
