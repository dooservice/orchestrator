from __future__ import annotations

from fastapi import FastAPI
from spica.config.config import Config
from spica.modules.ports import Ports
from spica.modules.registry import Module
from spica.security.tokens import TokenGenerator

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.api import AgentRepository, EnrollmentService, EnrollmentTokenRepository
from dooservice_orchestrator.modules.nats_identity.api import NatsConfig

from .cloud_init import CloudInit
from .config import ProvisioningConfig
from .repository import CloudCredentialRepository, ProvisionedServerRepository
from .router import CloudCredentialsController, ProvisionedServersController
from .service import ServerProvisioning


class ProvisioningModule(Module):
    name = "provisioning"
    provides = (ServerProvisioning,)
    config_sections = (ProvisioningConfig,)
    orm_model_modules = ("dooservice_orchestrator.modules.provisioning.models",)

    def __init__(self) -> None:
        self.routers = (
            CloudCredentialsController().router,
            ProvisionedServersController().router,
        )

    async def on_startup(self, app: FastAPI) -> None:
        config = Ports.of(app).get(Config)
        tokens = EnrollmentTokenRepository()
        Ports.of(app).provide(
            ServerProvisioning,
            ServerProvisioning(
                CloudCredentialRepository(TokenCipher.of(config)),
                ProvisionedServerRepository(),
                EnrollmentService(AgentRepository(), tokens, TokenGenerator()),
                tokens,
                AgentRepository(),
                CloudInit(
                    config.section(ProvisioningConfig).install_script_url,
                    config.server.public_url,
                    config.section(ProvisioningConfig).agent_nats_url or config.section(NatsConfig).agent_url,
                ),
            ),
        )
