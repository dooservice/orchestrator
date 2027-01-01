from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from spica.modules.ports import Ports

from .service import ServerProvisioning


class ProvisioningDependencies:
    @staticmethod
    def provide_provisioning(request: Request) -> ServerProvisioning:
        return Ports.of(request.app).get(ServerProvisioning)


ServerProvisioningDep = Annotated[ServerProvisioning, Depends(ProvisioningDependencies.provide_provisioning)]
