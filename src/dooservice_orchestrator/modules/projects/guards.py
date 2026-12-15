from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any
import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI, Request

from dooservice_orchestrator.modules.access.api import AccessService
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.access.errors import ProjectNotFoundError
from dooservice_orchestrator.modules.access.ports import OrgStandingPort
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .domain import ProjectAccess, ProjectAgent
from .errors import ProjectLockedError, ProjectOnHoldError
from .ports import ProjectHoldPort
from .repository import ProjectRepository

ProjectAccessDependency = Callable[..., Coroutine[Any, Any, ProjectAccess]]


class ProjectGuard:
    """Authorizes a permission and resolves the project's mapping and agent. Someone with no way
    in gets the same 404 as an unknown project, so existence cannot be probed.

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
        async def authorize(project_id: uuid.UUID, request: Request, user_id: CurrentUserId) -> ProjectAccess:
            return await ProjectGuard.resolve(request.app, project_id, user_id, permission, unlocked)

        return authorize

    @staticmethod
    async def resolve(
        app: FastAPI, project_id: uuid.UUID, user_id: uuid.UUID, permission: Permission, unlocked: bool = False
    ) -> ProjectAccess:
        """For a route through `require`, and for callers outside one: MCP, an approval."""
        mapping = await ProjectRepository().find(project_id)
        if mapping is None:
            raise ProjectNotFoundError(str(project_id))
        access = AccessService(Ports.of(app).get(OrgStandingPort))
        membership = await access.resolve_in(mapping.org_id, project_id, user_id, permission)
        await ProjectGuard.admit(app, mapping, permission, unlocked)
        agent = await AgentRepository().get(mapping.agent_id)
        return ProjectAccess(membership=membership, mapping=mapping, agent=agent)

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
