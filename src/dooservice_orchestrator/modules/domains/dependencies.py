from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .delivery import ProxyConfigDelivery
from .ports import PlatformDomainsPort


class DomainsDependencies:
    @staticmethod
    def provide_platform_domains(request: Request) -> PlatformDomainsPort:
        return Ports.of(request.app).get(PlatformDomainsPort)

    @staticmethod
    def provide_proxy_config_delivery(request: Request) -> ProxyConfigDelivery:
        return Ports.of(request.app).get(ProxyConfigDelivery)


PlatformDomainsDep = Annotated[PlatformDomainsPort, Depends(DomainsDependencies.provide_platform_domains)]


ProxyConfigDeliveryDep = Annotated["ProxyConfigDelivery", Depends(DomainsDependencies.provide_proxy_config_delivery)]
