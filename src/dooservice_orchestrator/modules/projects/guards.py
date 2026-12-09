from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any
import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI, Request

from dooservice_orchestrator.modules.access.api import AccessService, AccessServiceDep
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.access.ports import OrgStandingPort
from dooservice_orchestrator.modules.agents.api import AgentRepository, AgentRepositoryDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .dependencies import ProjectRepositoryDep
from .domain import ProjectAccess, ProjectAgent
from .errors import ProjectLockedError, ProjectOnHoldError
from .ports import ProjectHoldPort
from .repository import ProjectRepository

ProjectAccessDependency = Callable[..., Coroutine[Any, Any, ProjectAccess]]


class ProjectGuard:
    """Authorizes a permission and resolves the project's mapping and agent.

    A held project is refused every permission in `changes` with 423. Reading, downloading
    backups and deleting stay: the data is the customer's.
    """

    changes = frozenset(
        {
            Permission.PROJECT_UPDATE,
            Permission.ENVIRONMENT_CREATE,
            Permission.ENVIRONMENT_OPERATE,
            Permission.ENVIRONMENT_CONSOLE,
            Permission.CODE_PUBLISH,
            Permission.DOMAIN_MANAGE,
            Permission.BACKUP_CREATE,
            Permission.BACKUP_RESTORE,
            Permission.DEPLOYMENT_ROLLBACK,
            Permission.SUBMODULE_MANAGE,
        }
    )

    @staticmethod
    def require(permission: Permission, unlocked: bool = False) -> ProjectAccessDependency:
        async def authorize(
            project_id: uuid.UUID,
            request: Request,
            user_id: CurrentUserId,
            access_service: AccessServiceDep,
            projects: ProjectRepositoryDep,
            agents: AgentRepositoryDep,
        ) -> ProjectAccess:
            membership = await access_service.resolve(project_id, user_id, permission)
            mapping = await projects.get(project_id)
            await ProjectGuard.admit(request.app, mapping, permission, unlocked)
            agent = await agents.get(mapping.agent_id)
            return ProjectAccess(membership=membership, mapping=mapping, agent_pk=agent.id, agent_id=agent.agent_id)

        return authorize

    @staticmethod
    async def resolve(
        app: FastAPI, project_id: uuid.UUID, user_id: uuid.UUID, permission: Permission, unlocked: bool = False
    ) -> ProjectAccess:
        """The same answer as the route guard, for callers outside a route: MCP, an approval."""
        membership = await AccessService(Ports.of(app).get(OrgStandingPort)).resolve(project_id, user_id, permission)
        mapping = await ProjectRepository().get(project_id)
        await ProjectGuard.admit(app, mapping, permission, unlocked)
        agent = await AgentRepository().get(mapping.agent_id)
        return ProjectAccess(membership=membership, mapping=mapping, agent_pk=agent.id, agent_id=agent.agent_id)

    @staticmethod
    async def admit(app: FastAPI, mapping: ProjectAgent, permission: Permission, unlocked: bool = False) -> None:
        """What a project's state allows, whoever asks: a locked project, or a held one."""
        if unlocked and mapping.locked:
            raise ProjectLockedError(str(mapping.project_id))
        if permission in ProjectGuard.changes and mapping.org_id is not None:
            stage = await Ports.of(app).get(ProjectHoldPort).stage_of(mapping.org_id, mapping.project_id)
            if stage is not None:
                raise ProjectOnHoldError(str(mapping.project_id), stage)

    @staticmethod
    def require_unlocked(permission: Permission) -> ProjectAccessDependency:
        return ProjectGuard.require(permission, unlocked=True)
