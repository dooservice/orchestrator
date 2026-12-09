"""The platform's domain for other modules: its settings, the names published in it and the DNS provider."""

from __future__ import annotations

from .config import PlatformDomainConfig
from .dependencies import PlatformDomainsDep, ProxyConfigDeliveryDep
from .repository import PublishedHostnameRepository
from .service import DnsProviderFactory
from .wildcard import ServerWildcard

__all__ = [
    "DnsProviderFactory",
    "PlatformDomainConfig",
    "PlatformDomainsDep",
    "ProxyConfigDeliveryDep",
    "PublishedHostnameRepository",
    "ServerWildcard",
]
