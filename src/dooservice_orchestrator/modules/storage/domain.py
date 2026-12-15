from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import uuid

import msgspec


class BackupPlace(StrEnum):
    """Where a copy of a backup is kept off its server: the platform's storage, its vault, or the
    customer's own bucket."""

    PRIMARY = "primary"
    VAULT = "vault"
    OWN = "own"


class Destination(msgspec.Struct):
    """One place a copy can go; past this struct platform and customer destinations are alike."""

    name: str
    endpoint: str
    access_key: str
    secret_key: str
    bucket: str
    region: str
    owned_by_customer: bool = False
    role: str = "primary"
    kept_days: int = 0
    area: str = ""
    locked_days: int = 0
    files_kept_days: int = 0
    files_locked_days: int = 0
    writing: bool = True

    @property
    def vault(self) -> bool:
        return self.role == "vault"

    @property
    def generations(self) -> bool:
        """A vault that keeps the filestore files of its copies, by generation."""
        return self.vault and self.files_kept_days > 0


class StoredDownload(msgspec.Struct):
    url: str
    object_key: str
    seal_key: str = ""
    sha256: str = ""


class CustomerStorage(msgspec.Struct):
    """An organization's own bucket, as the API returns it.

    Deliberately without the secret key, so no response can leak it. `access_key_hint` is
    the last four characters.
    """

    org_id: uuid.UUID
    endpoint: str
    bucket: str
    region: str
    access_key_hint: str


class ProjectHolding(msgspec.Struct):
    project_id: str
    project_name: str
    used_bytes: int


class Location(msgspec.Struct):
    """`available`: the platform has built it; `active`: this organization's backups go there."""

    position: int
    name: str
    available: bool
    active: bool
    used_bytes: int
    projects: list[ProjectHolding]


@dataclass
class FleetBackup:
    dry_run: bool = True
    done: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        if self.dry_run:
            return f"would back up {len(self.done)} production environments, one at a time"
        return f"backed up {len(self.done)} production environments, {len(self.failed)} failed"
