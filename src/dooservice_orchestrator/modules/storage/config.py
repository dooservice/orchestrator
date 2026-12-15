from __future__ import annotations

from typing import ClassVar

import msgspec

from .constants import VAULT_GENERATION_SPAN


class StorageDestinationConfig(msgspec.Struct, forbid_unknown_fields=True):
    """One place the platform keeps backups, and the credentials to write there.

    Servers never see these keys; the orchestrator signs URLs with them. They stay in the
    config file, not the database, because `TokenCipher` derives its key from
    `session.secret` in this same file.

    `name` is written into every `backup_copies` row: renaming it orphans existing backups.
    `role` is `primary` (written to and pruned by retention) or `vault` (one weekly copy in a
    bucket that locks it and expires it after `kept_days`; never counted as a location).
    `area` is `eu`, `na`, `sa` or `ap`, never the provider. The bucket enforces `locked_days`.

    A vault with `files_kept_days` keeps copies under `copies/` and filestore files under
    `files/`, by generation; its bucket locks and expires `files/` after `files_locked_days`
    and `files_kept_days`, which must outlast a copy made on a generation's last day. A vault
    with `writing` false takes nothing new and is read until its bucket has expired it all.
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
    files_kept_days: int = 0
    files_locked_days: int = 0
    writing: bool = True

    def __post_init__(self) -> None:
        if self.role not in ("primary", "vault"):
            raise ValueError(f"storage destination {self.name!r}: role must be primary or vault, not {self.role!r}")
        if self.role != "vault" and (self.files_kept_days or self.files_locked_days or not self.writing):
            raise ValueError(f"storage destination {self.name!r}: only a vault keeps files or stops writing")
        if self.files_kept_days and self.files_kept_days < self.kept_days + VAULT_GENERATION_SPAN:
            raise ValueError(
                f"storage destination {self.name!r}: files_kept_days must be at least"
                f" {self.kept_days + VAULT_GENERATION_SPAN}, or a copy outlives its files"
            )
        if self.files_kept_days and self.files_locked_days < self.locked_days + VAULT_GENERATION_SPAN:
            raise ValueError(
                f"storage destination {self.name!r}: files_locked_days must be at least"
                f" {self.locked_days + VAULT_GENERATION_SPAN}, or a locked copy's files are not"
            )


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
