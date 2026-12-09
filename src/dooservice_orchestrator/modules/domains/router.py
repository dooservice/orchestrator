from __future__ import annotations

from dooservice_kernel.dependencies import AppConfig
from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .config import PlatformDomainConfig
from .schemas import PlatformDomainResponse


class PlatformDomainController:
    """Read-only by design: the domain is operated from the config file and no route returns a credential."""

    def __init__(self) -> None:
        self.router = APIRouter(tags=["domains"])
        self.router.add_api_route(
            "/platform-domain", self.platform_domain, methods=["GET"], response_model=PlatformDomainResponse
        )

    async def platform_domain(self, user_id: CurrentUserId, config: AppConfig) -> PlatformDomainResponse:
        platform = config.section(PlatformDomainConfig)
        return PlatformDomainResponse(
            base_domain=platform.base_domain,
            secondary_domains=platform.secondary_domains,
            dns_managed=bool(platform.dns.provider),
        )
