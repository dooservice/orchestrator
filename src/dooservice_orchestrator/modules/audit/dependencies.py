from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from .ports import AuditTrailDep
from .project_actions import ProjectActions
from .repository import AuditRepository


class AuditDependencies:
    @staticmethod
    def provide_project_actions(trail: AuditTrailDep) -> ProjectActions:
        return ProjectActions(trail)

    @staticmethod
    def provide_audit_repository() -> AuditRepository:
        return AuditRepository()


ProjectActionsDep = Annotated[ProjectActions, Depends(AuditDependencies.provide_project_actions)]
AuditRepositoryDep = Annotated[AuditRepository, Depends(AuditDependencies.provide_audit_repository)]
