from __future__ import annotations

from collections.abc import Sequence

from fastapi import FastAPI
from spica.config.config import Config
from spica.modules.ports import Ports
from spica.modules.registry import Listener, Module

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
