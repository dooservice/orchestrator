from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .ports import OrgStandingPort
from .service import AccessService


class AccessDependencies:
    @staticmethod
    def provide_org_standing_port(request: Request) -> OrgStandingPort:
        return Ports.of(request.app).get(OrgStandingPort)

    @staticmethod
    def provide_access_service(org_standing: OrgStandingPortDep) -> AccessService:
        return AccessService(org_standing)


OrgStandingPortDep = Annotated[OrgStandingPort, Depends(AccessDependencies.provide_org_standing_port)]


AccessServiceDep = Annotated[AccessService, Depends(AccessDependencies.provide_access_service)]
