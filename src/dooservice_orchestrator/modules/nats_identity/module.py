from __future__ import annotations

from collections.abc import Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.nats_identity.service import CredentialService

from .config import NatsConfig
from .ports import AgentRecords
from .renewal import CredentialRenewal
from .router import AgentCredentialsController
from .selfcheck import IdentitySelfCheck


class NatsIdentityModule(Module):
    name = "nats_identity"
    requires = (AgentRecords,)
    config_sections = (NatsConfig,)

    def __init__(self) -> None:
        self.routers = (AgentCredentialsController().router,)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (
            IdentitySelfCheck(Ports.of(app).get(Config).section(NatsConfig).creds_path),
            CredentialRenewal(Ports.of(app).get(CredentialService), Ports.of(app).get(AgentRecords)),
        )
