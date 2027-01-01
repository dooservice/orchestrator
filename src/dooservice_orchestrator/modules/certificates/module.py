from __future__ import annotations

from collections.abc import Mapping, Sequence

from fastapi import FastAPI
from spica.config.config import Config
from spica.events.events import Handler
from spica.modules.ports import Ports
from spica.modules.registry import Listener, Module

from dooservice_dns import DnsManagerFactory
from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.events import AgentDeleted
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.api import (
    DnsProviderFactory,
    PlatformDomainConfig,
    PublishedHostnameRepository,
)

from .repository import AcmeAccountRepository, AgentCertificateRepository
from .router import CertificatesController
from .service import CertificateService
from .sweeper import CertificateSweeper


class CertificatesModule(Module):
    name = "certificates"
    provides = (CertificateService,)
    orm_model_modules = ("dooservice_orchestrator.modules.certificates.models",)

    def __init__(self) -> None:
        self.routers = (CertificatesController().router,)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {AgentDeleted: self.agent_deleted}

    async def agent_deleted(self, event: AgentDeleted) -> None:
        await AgentCertificateRepository().forget(event.agent_pk)

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        platform = config.section(PlatformDomainConfig)
        provider = DnsProviderFactory.build(platform.dns)
        ports.provide(
            CertificateService,
            CertificateService(
                ports.get(JobTransport),
                AcmeAccountRepository(TokenCipher.of(config)),
                AgentCertificateRepository(),
                DnsManagerFactory.create_dns_manager(provider) if provider else None,
                platform.acme_email,
                staging=platform.acme_staging,
            ),
        )

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (
            CertificateSweeper(Ports.of(app).get(CertificateService), AgentRepository(), PublishedHostnameRepository()),
        )
