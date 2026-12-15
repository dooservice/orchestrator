from __future__ import annotations

from typing import TYPE_CHECKING
import uuid

from .domain import (
    MembershipAccess,
    Permission,
    ProjectId,
    ProjectRole,
    ProjectStanding,
)
from .errors import PermissionDeniedError, ProjectNotFoundError

if TYPE_CHECKING:
    from .ports import OrgStandingPort


class AccessService:
    """Who may do what to a project.

    The owning organization is the only way in: a member's role there applies to every
    project it owns, and each role's permissions are fixed, never configured per project.
    """

    def __init__(self, org_standing: OrgStandingPort) -> None:
        self.org_standing = org_standing

    async def role_in(self, project_id: ProjectId, user_id: uuid.UUID) -> ProjectRole | None:
        standing = await self.org_standing.floor_for(project_id, user_id)
        return standing.role if standing else None

    async def roles_per_project(self, user_id: uuid.UUID) -> dict[ProjectId, ProjectRole]:
        return {project_id: standing.role for project_id, standing in (await self.standings(user_id)).items()}

    async def standings(self, user_id: uuid.UUID) -> dict[ProjectId, ProjectStanding]:
        return await self.org_standing.floors_for(user_id)

    async def resolve(self, project_id: ProjectId, user_id: uuid.UUID, permission: Permission) -> MembershipAccess:
        """Someone with no way in gets the same 404 as an unknown project, so existence cannot be probed."""
        return self.admitted(project_id, user_id, permission, await self.org_standing.floor_for(project_id, user_id))

    async def resolve_in(
        self, org_id: uuid.UUID | None, project_id: ProjectId, user_id: uuid.UUID, permission: Permission
    ) -> MembershipAccess:
        """The same answer as `resolve`, for a caller that has already read the project's organization."""
        standing = await self.org_standing.floor_in(org_id, project_id, user_id)
        return self.admitted(project_id, user_id, permission, standing)

    @staticmethod
    def admitted(
        project_id: ProjectId, user_id: uuid.UUID, permission: Permission, standing: ProjectStanding | None
    ) -> MembershipAccess:
        if standing is None:
            raise ProjectNotFoundError(str(project_id))
        if permission not in standing.permissions:
            raise PermissionDeniedError(str(permission), str(standing.role))
        return MembershipAccess(
            project_id=project_id, user_id=user_id, role=standing.role, permissions=standing.permissions
        )

    async def list_permitted_project_ids(self, user_id: uuid.UUID, permission: Permission) -> list[ProjectId]:
        standings = await self.standings(user_id)
        return [project_id for project_id, standing in standings.items() if permission in standing.permissions]
