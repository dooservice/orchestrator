from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from .domain import Actor, AuditAction, AuditScope, AuditValue, Subject, SubjectKind
from .ports import AuditTrail

if TYPE_CHECKING:
    from dooservice_orchestrator.modules.projects.domain import ProjectAccess


class ProjectActions:
    """What a member does inside a project, written with the project's name so the entry
    still reads after the project is gone."""

    def __init__(self, trail: AuditTrail) -> None:
        self.trail = trail

    async def record(
        self,
        access: ProjectAccess,
        action: AuditAction,
        subject: Subject | None = None,
        data: Mapping[str, AuditValue] | None = None,
    ) -> None:
        await self.trail.record(
            Actor.user(access.user_id),
            action,
            subject or Subject(SubjectKind.PROJECT, str(access.project_id)),
            AuditScope(access.mapping.org_id, access.project_id),
            {"project_name": access.mapping.project_name, **(data or {})},
        )

    async def on_environment(
        self,
        access: ProjectAccess,
        action: AuditAction,
        environment_id: str,
        data: Mapping[str, AuditValue] | None = None,
    ) -> None:
        await self.record(access, action, Subject(SubjectKind.ENVIRONMENT, environment_id), data)
