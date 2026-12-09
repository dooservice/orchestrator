from __future__ import annotations

from enum import StrEnum
import uuid

import msgspec

ProjectId = uuid.UUID


class ProjectRole(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"

    @property
    def permissions(self) -> frozenset[Permission]:
        """Each role holds the one below it; an admin holds every permission, new ones included."""
        viewer = frozenset(
            {
                Permission.PROJECT_READ,
                Permission.ENVIRONMENT_READ,
                Permission.ENVIRONMENT_LOGS,
                Permission.DOMAIN_READ,
                Permission.BACKUP_READ,
                Permission.DEPLOYMENT_READ,
                Permission.SUBMODULE_READ,
                Permission.AGENT_READ,
            }
        )
        if self is ProjectRole.VIEWER:
            return viewer
        if self is ProjectRole.DEVELOPER:
            return viewer | {
                Permission.ENVIRONMENT_CREATE,
                Permission.ENVIRONMENT_OPERATE,
                Permission.ENVIRONMENT_CONSOLE,
                Permission.CODE_PUBLISH,
                Permission.ENVIRONMENT_DELETE,
                Permission.DOMAIN_MANAGE,
                Permission.BACKUP_CREATE,
                Permission.BACKUP_DOWNLOAD,
                Permission.DEPLOYMENT_ROLLBACK,
                Permission.SUBMODULE_MANAGE,
            }
        return frozenset(Permission)


class Permission(StrEnum):
    PROJECT_READ = "project:read"
    PROJECT_UPDATE = "project:update"
    PROJECT_DELETE = "project:delete"

    ENVIRONMENT_READ = "environment:read"
    ENVIRONMENT_LOGS = "environment:logs"
    ENVIRONMENT_CREATE = "environment:create"
    ENVIRONMENT_OPERATE = "environment:operate"
    ENVIRONMENT_DELETE = "environment:delete"
    ENVIRONMENT_CONSOLE = "environment:console"
    ENVIRONMENT_CONSOLE_PRODUCTION = "environment:console:production"

    CODE_PUBLISH = "code:publish"

    DOMAIN_READ = "domain:read"
    DOMAIN_MANAGE = "domain:manage"

    BACKUP_READ = "backup:read"
    BACKUP_CREATE = "backup:create"
    BACKUP_DOWNLOAD = "backup:download"
    BACKUP_RESTORE = "backup:restore"

    DEPLOYMENT_READ = "deployment:read"
    DEPLOYMENT_ROLLBACK = "deployment:rollback"

    SUBMODULE_READ = "submodule:read"
    SUBMODULE_MANAGE = "submodule:manage"

    AGENT_READ = "agent:read"
    AGENT_DELETE = "agent:delete"


class ProjectStanding(msgspec.Struct, frozen=True):
    """A role in a project plus permissions the organization grants on top, such as production's console."""

    role: ProjectRole
    granted: frozenset[Permission] = frozenset()

    @property
    def permissions(self) -> frozenset[Permission]:
        return self.role.permissions | self.granted


class MembershipAccess(msgspec.Struct):
    project_id: ProjectId
    user_id: uuid.UUID
    role: ProjectRole
    permissions: frozenset[Permission]
