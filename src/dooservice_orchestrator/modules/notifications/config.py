from __future__ import annotations

from typing import ClassVar

import msgspec


class BrandConfig(msgspec.Struct, forbid_unknown_fields=True):
    """`owner_name` signs the footer of every email, linked to `owner_url` when there is one;
    empty, the footer carries no name."""

    section: ClassVar[str] = "brand"

    product_name: str = "dooservice"
    primary_color: str = "#2A7F8A"
    logo_url: str = "https://app.dooservice.sh/logo.svg"
    owner_name: str = ""
    owner_url: str = ""


class EmailConfig(msgspec.Struct, forbid_unknown_fields=True):
    section: ClassVar[str] = "email"

    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    from_address: str = ""
    use_tls: bool = True
    use_ssl: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.host)
