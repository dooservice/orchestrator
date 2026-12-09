from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .service import ServerProvisioning


class ProvisioningDependencies:
    @staticmethod
    def provide_provisioning(request: Request) -> ServerProvisioning:
        return Ports.of(request.app).get(ServerProvisioning)


ServerProvisioningDep = Annotated[ServerProvisioning, Depends(ProvisioningDependencies.provide_provisioning)]
