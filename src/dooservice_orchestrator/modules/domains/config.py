from __future__ import annotations

from typing import ClassVar

import msgspec


class PlatformDnsConfig(msgspec.Struct, forbid_unknown_fields=True):
    """The credentials for the platform's DNS zone; the only copy, never sent anywhere.

    Kept in the config file rather than the database: `TokenCipher` derives its key from
    `session.secret` in this same file, so sealing it into a row gains no isolation.
    `provider` names which `AnyDnsProvider` variant the fields build.
    """

    provider: str = ""
    cloudflare_api_token: str = ""
    cloudflare_email: str = ""
    cloudflare_global_key: str = ""


class PlatformDomainConfig(msgspec.Struct, forbid_unknown_fields=True):
    """One domain for the whole platform, not one per server.

    An empty `base_domain` disables it: no records are created and agents are told nothing.
    """

    section: ClassVar[str] = "platform_domain"

    base_domain: str = ""
    secondary_domains: list[str] = msgspec.field(default_factory=list)
    acme_email: str = ""
    acme_staging: bool = False
    dashboard_enabled: bool = False
    dashboard_domain: str = ""
    dns: PlatformDnsConfig = msgspec.field(default_factory=PlatformDnsConfig)

    @property
    def enabled(self) -> bool:
        return bool(self.base_domain)
