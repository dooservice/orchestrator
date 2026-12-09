from __future__ import annotations

from typing import ClassVar

import msgspec


class StorageDestinationConfig(msgspec.Struct, forbid_unknown_fields=True):
    """One place the platform keeps backups, and the credentials to write there.

    Servers never see these keys; the orchestrator signs URLs with them. They stay in the
    config file, not the database, because `TokenCipher` derives its key from
    `session.secret` in this same file.

    `name` is written into every `backup_copies` row: renaming it orphans existing backups.
    `role` is `primary` (written to and pruned by retention) or `vault` (one weekly copy in a
    bucket that locks it and expires it after `kept_days`; never counted as a location).
    `area` is `eu`, `na`, `sa` or `ap`, never the provider. The bucket enforces `locked_days`.
    """

    name: str
    endpoint: str
    access_key: str
    secret_key: str
    bucket: str = "dooservice-backups"
    region: str = "us-east-1"
    role: str = "primary"
    kept_days: int = 35
    area: str = ""
    locked_days: int = 14

    def __post_init__(self) -> None:
        if self.role not in ("primary", "vault"):
            raise ValueError(f"storage destination {self.name!r}: role must be primary or vault, not {self.role!r}")


class PlatformStorageConfig(msgspec.Struct, forbid_unknown_fields=True):
    """Where the platform keeps backups off the servers that made them.

    Every destination gets a copy of every backup; an empty list keeps every backup on its
    own server. `seal_key` (32 random bytes, base64) derives each organization's sealing key
    and must also be kept off this server, or losing it loses every sealed backup. Empty
    seals nothing.
    """

    section: ClassVar[str] = "platform_storage"

    destinations: list[StorageDestinationConfig] = msgspec.field(default_factory=list)
    seal_key: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.destinations)
