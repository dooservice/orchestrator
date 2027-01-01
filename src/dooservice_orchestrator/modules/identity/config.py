from __future__ import annotations

from typing import ClassVar

import msgspec


class OAuthAppConfig(msgspec.Struct, forbid_unknown_fields=True):
    client_id: str
    client_secret: str


class AuthConfig(msgspec.Struct, forbid_unknown_fields=True):
    """How people sign in: the OAuth apps, and whether new accounts may be created."""

    section: ClassVar[str] = "auth"

    allow_signups: bool = True

    google: OAuthAppConfig | None = None
    github: OAuthAppConfig | None = None
