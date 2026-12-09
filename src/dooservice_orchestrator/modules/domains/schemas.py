from __future__ import annotations

from dooservice_kernel.http import Schema


class PlatformDomainResponse(Schema):
    """Never carries the DNS credential; no endpoint returns it."""

    base_domain: str
    secondary_domains: list[str]
    dns_managed: bool
