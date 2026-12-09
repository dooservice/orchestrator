from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep

from .service import LiveCredentials


class LiveDependencies:
    @staticmethod
    def provide_live_credentials(credentials: CredentialServiceDep, transport: AppTransport) -> LiveCredentials:
        return LiveCredentials(credentials, transport)


LiveCredentialsDep = Annotated[LiveCredentials, Depends(LiveDependencies.provide_live_credentials)]
