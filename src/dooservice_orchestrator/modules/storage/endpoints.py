from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from .errors import StorageEndpointNotAllowedError


class PublicEndpoints:
    @staticmethod
    async def addresses_of(host: str, port: int) -> list[str]:
        answers = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return [str(answer[4][0]) for answer in answers]

    @staticmethod
    async def ensure_public_endpoint(endpoint: str) -> None:
        """Refuse an address that is not https or that resolves inside a private network.

        The orchestrator connects to a customer's bucket, so a private address would let a
        customer reach services on the orchestrator's network.
        """
        parts = urlsplit(endpoint)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise StorageEndpointNotAllowedError(endpoint)
        try:
            addresses = await PublicEndpoints.addresses_of(parts.hostname, parts.port or 443)
        except (socket.gaierror, UnicodeError) as unresolved:
            raise StorageEndpointNotAllowedError(endpoint) from unresolved
        for each in addresses:
            if not ipaddress.ip_address(each).is_global:
                raise StorageEndpointNotAllowedError(endpoint)
