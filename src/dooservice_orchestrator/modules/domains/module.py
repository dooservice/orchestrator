from __future__ import annotations

from fastapi import FastAPI
from spica.config.config import Config
from spica.modules.ports import Ports
from spica.modules.registry import Module

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort

from .config import PlatformDomainConfig
from .delivery import ProxyConfigDelivery
from .router import PlatformDomainController
from .service import NullPlatformDomains, PlatformDomains


class DomainsModule(Module):
    """Boots before agents: enrollment answers with the domain."""

    name = "domains"
    provides = (
        PlatformDomainsPort,
        ProxyConfigDelivery,
    )
    config_sections = (PlatformDomainConfig,)
    orm_model_modules = ("dooservice_orchestrator.modules.domains.models",)

    def __init__(self) -> None:
        self.routers = (PlatformDomainController().router,)

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        platform = config.section(PlatformDomainConfig)
        ports.provide(
            PlatformDomainsPort, PlatformDomains.from_config(platform) if platform.enabled else NullPlatformDomains()
        )
        ports.provide(ProxyConfigDelivery, ProxyConfigDelivery(platform, ports.get(JobTransport)))
