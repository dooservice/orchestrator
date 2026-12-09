from __future__ import annotations

from typing import ClassVar

import msgspec


class GitHubConfig(msgspec.Struct, forbid_unknown_fields=True):
    section: ClassVar[str] = "github"

    client_id: str = ""
    client_secret: str = ""
    webhook_secret: str = ""
    #: A GitHub App, optional: with it a server reads repositories with a short-lived token for
    #: exactly those, instead of the connected account's. Its key stays in a file.
    app_id: str = ""
    app_private_key_file: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)
