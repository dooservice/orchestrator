from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .dependencies import CustomDomainsDep
from .ownership import EnvironmentOwnership
from .schemas import CustomDomainReply, DomainRemovedResponse, SetDomainRequest

DomainManageAccess = Annotated[
    ProjectAccess, Depends(EnvironmentOwnership.require(ProjectGuard.require(Permission.DOMAIN_MANAGE)))
]


class DomainsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}/environments/{environment_id}/domain", tags=["domains"])
        self.router.add_api_route("", self.set_domain, methods=["PUT"], response_model=CustomDomainReply)
        self.router.add_api_route("", self.remove_domain, methods=["DELETE"], response_model=DomainRemovedResponse)
        self.router.add_api_route("/verify", self.verify_domain, methods=["POST"], response_model=CustomDomainReply)

    async def set_domain(
        self, environment_id: str, data: SetDomainRequest, access: DomainManageAccess, domains: CustomDomainsDep
    ) -> CustomDomainReply:
        return await domains.set(access, environment_id, data.domain)

    async def remove_domain(
        self, environment_id: str, access: DomainManageAccess, domains: CustomDomainsDep
    ) -> DomainRemovedResponse:
        return await domains.remove(access, environment_id)

    async def verify_domain(
        self, environment_id: str, access: DomainManageAccess, domains: CustomDomainsDep
    ) -> CustomDomainReply:
        return await domains.verify(access, environment_id)
