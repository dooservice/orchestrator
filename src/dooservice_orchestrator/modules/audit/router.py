from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Query

from dooservice_orchestrator.modules.identity.api import UserRepositoryDep
from dooservice_orchestrator.modules.orgs.api import OrgOwnerAccess

from .constants import PAGE_SIZE, PAGE_SIZE_MAX
from .dependencies import AuditRepositoryDep
from .domain import SubjectKind
from .schemas import AuditEntryResponse, AuditPageResponse


class AuditController:
    """Owners only: the trail names who did what across the whole organization."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/audit", tags=["audit"])
        self.router.add_api_route("", self.page, methods=["GET"], response_model=AuditPageResponse)

    async def page(
        self,
        access: OrgOwnerAccess,
        trail: AuditRepositoryDep,
        users: UserRepositoryDep,
        before: Annotated[int | None, Query(ge=1)] = None,
        limit: Annotated[int, Query(ge=1, le=PAGE_SIZE_MAX)] = PAGE_SIZE,
        action: Annotated[str | None, Query(max_length=48)] = None,
        project_id: uuid.UUID | None = None,
    ) -> AuditPageResponse:
        entries = await trail.page_for_org(access.org_id, before, limit + 1, action or None, project_id)
        shown = entries[:limit]
        members = {uuid.UUID(entry.subject_id) for entry in shown if entry.subject_kind == SubjectKind.MEMBER}
        names = {str(user.id): user.email for user in await users.list_by_ids(list(members))}
        return AuditPageResponse(
            entries=[AuditEntryResponse.of(entry, names) for entry in shown],
            next_before=shown[-1].sequence if len(entries) > limit else None,
        )
