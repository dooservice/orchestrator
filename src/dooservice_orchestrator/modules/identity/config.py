from __future__ import annotations

from typing import ClassVar

import msgspec


class OAuthAppConfig(msgspec.Struct, forbid_unknown_fields=True):
    client_id: str
    client_secret: str


class AuthConfig(msgspec.Struct, forbid_unknown_fields=True):
    section: ClassVar[str] = "auth"

    google: OAuthAppConfig | None = None
    github: OAuthAppConfig | None = None
