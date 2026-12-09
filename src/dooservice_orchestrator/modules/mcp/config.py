from __future__ import annotations

from typing import ClassVar
from urllib.parse import urlparse

import msgspec


class McpConfig(msgspec.Struct, forbid_unknown_fields=True):
    """The MCP server agents call Dooservice through: off until its host points here."""

    section: ClassVar[str] = "mcp"

    enabled: bool = False
    public_url: str = "https://mcp.dooservice.sh"

    @property
    def host(self) -> str:
        return urlparse(self.public_url).netloc

    @property
    def issuer(self) -> str:
        return self.public_url.rstrip("/")
