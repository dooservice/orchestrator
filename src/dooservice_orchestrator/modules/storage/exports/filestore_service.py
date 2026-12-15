"""Signing and deleting an environment's filestore files.

Never deleting from a vault, which expires by age, and never a destination that seals: a
file shared by many backups would need a sealing of its own, so those stay zips. A vault
that keeps files takes them in the folder of their generation, only from an agent that
announces it sends them, through links bound to each file's SHA-1.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_s3 import ObjectBatch

from ..constants import DOWNLOAD_EXPIRY_SECONDS, UPLOAD_EXPIRY_SECONDS
from ..domain import Destination
from ..errors import StorageNotConfiguredError, VaultFilesRefusedError
from ..filestore_keys import FilestoreKeys
from ..presign import PresignService
from ..service import BackupStorage
from ..vault.generations import VaultGenerations
from ..vault.vault import VaultPolicy
from .filestore_schemas import AgentFilestoreRequest


class FilestoreStorage:
    def __init__(
        self, storage: BackupStorage, org_id: uuid.UUID, data: AgentFilestoreRequest, vault_files: bool = False
    ) -> None:
        self.storage = storage
        self.org_id = org_id
        self.data = data
        self.vault_files = vault_files
        self.keys = FilestoreKeys(org_id, data.project_name, data.environment_name, data.generation)

    async def uploads(self) -> dict:
        if self.data.destination:
            return await self.vault_uploads()
        targets = await self.storage.destinations.for_writing(self.org_id)
        incremental = bool(targets) and not any(self.storage.sealing.seals(target) for target in targets)
        vault = await self.due_vault() if targets and self.data.filename else None
        if not incremental:
            return {"incremental": False, "destinations": [], "vault_due": vault is not None}
        keys = self.keys.keys(self.data.digests)
        entries = [
            {"destination": target.name, "urls": await self.batch(target).signed_puts(keys, UPLOAD_EXPIRY_SECONDS)}
            for target in targets
        ]
        return {
            "incremental": True,
            "destinations": entries,
            "vault_due": vault is not None,
            "vault_files": self.files_place(vault),
        }

    async def due_vault(self) -> Destination | None:
        policy = VaultPolicy()
        for vault in self.storage.destinations.vaults():
            if await policy.wants(vault, self.data.environment_id, self.data.filename):
                return vault
        return None

    def takes_files(self, vault: Destination) -> bool:
        return self.vault_files and vault.generations and vault.writing and not self.storage.sealing.seals(vault)

    def files_place(self, vault: Destination | None) -> dict | None:
        """Where the vault wants this backup's files, when it wants the backup rather than a zip."""
        if vault is None or not self.takes_files(vault):
            return None
        today = datetime.now(UTC).date()
        return {"destination": vault.name, "generation": VaultGenerations.of(self.data.environment_id, today)}

    async def vault_uploads(self) -> dict:
        vault = await self.reachable()
        generation = self.data.generation
        if not self.takes_files(vault) or not VaultGenerations.writable(
            self.data.environment_id, generation, datetime.now(UTC)
        ):
            raise VaultFilesRefusedError(vault.name)
        keys = self.keys.keys(self.data.digests)
        urls = await self.batch(vault).signed_checked_puts(keys, self.data.digests, UPLOAD_EXPIRY_SECONDS)
        return {"incremental": True, "destinations": [{"destination": vault.name, "urls": urls}]}

    async def downloads(self) -> list[str]:
        destination = await self.reachable()
        return await self.batch(destination).signed_gets(self.keys.keys(self.data.digests), DOWNLOAD_EXPIRY_SECONDS)

    async def listing(self) -> dict[str, int]:
        destination = await self.reachable()
        listed = await PresignService.client_for(destination).objects(prefix=self.keys.prefix)
        return {self.keys.digest_of(entry.key): entry.size for entry in listed if self.keys.holds(entry.key)}

    async def removed(self) -> list[str]:
        """Delete these files and say which went. Never from a vault."""
        destination = await self.reachable()
        if destination.vault:
            return []
        by_key = dict(zip(self.keys.keys(self.data.digests), self.data.digests, strict=True))
        return [by_key[key] for key in await self.batch(destination).removed(list(by_key))]

    async def reachable(self) -> Destination:
        """A generation is only read in a vault that keeps one."""
        destination = await self.storage.destinations.find(self.org_id, self.data.destination)
        if destination is None:
            raise StorageNotConfiguredError()
        if self.data.generation and not destination.generations:
            raise VaultFilesRefusedError(destination.name)
        return destination

    @staticmethod
    def batch(destination: Destination) -> ObjectBatch:
        return ObjectBatch(PresignService.client_for(destination))
