from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Annotated, Any
import uuid

from fastapi import Depends

from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .dependencies import OrgServiceDep
from .domain import OrgAccess, OrgRole

OrgAccessDependency = Callable[..., Coroutine[Any, Any, OrgAccess]]


class OrgGuard:
    """`org_id` resolves from the path when the route declares it, from the query string otherwise."""

    @staticmethod
    def require(minimum: OrgRole) -> OrgAccessDependency:
        async def authorize(org_id: uuid.UUID, user_id: CurrentUserId, orgs: OrgServiceDep) -> OrgAccess:
            return await orgs.resolve(org_id, user_id, minimum)

        return authorize


OrgMemberAccess = Annotated[OrgAccess, Depends(OrgGuard.require(OrgRole.VIEWER))]
OrgAdminAccess = Annotated[OrgAccess, Depends(OrgGuard.require(OrgRole.ADMIN))]
OrgOwnerAccess = Annotated[OrgAccess, Depends(OrgGuard.require(OrgRole.OWNER))]
