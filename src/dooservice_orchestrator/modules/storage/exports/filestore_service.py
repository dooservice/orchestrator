"""Signing and deleting an environment's filestore files.

Never the vault, which takes whole zips and expires by age, and never a destination that
seals: a file shared by many backups would need a sealing of its own, so those stay zips.
"""

from __future__ import annotations

import uuid

from dooservice_s3 import ObjectBatch

from ..constants import DOWNLOAD_EXPIRY_SECONDS, UPLOAD_EXPIRY_SECONDS
from ..domain import Destination
from ..errors import StorageNotConfiguredError
from ..filestore_keys import FilestoreKeys
from ..presign import PresignService
from ..service import BackupStorage
from ..vault.vault import VaultPolicy
from .filestore_schemas import AgentFilestoreRequest


class FilestoreStorage:
    def __init__(self, storage: BackupStorage, org_id: uuid.UUID, data: AgentFilestoreRequest) -> None:
        self.storage = storage
        self.org_id = org_id
        self.data = data
        self.keys = FilestoreKeys(org_id, data.project_name, data.environment_name)

    async def uploads(self) -> dict:
        targets = await self.storage.destinations.for_writing(self.org_id)
        incremental = bool(targets) and not any(self.storage.sealing.seals(target) for target in targets)
        due = bool(targets) and bool(self.data.filename) and await self.vault_due()
        if not incremental:
            return {"incremental": False, "destinations": [], "vault_due": due}
        keys = self.keys.keys(self.data.digests)
        entries = [
            {"destination": target.name, "urls": await self.batch(target).signed_puts(keys, UPLOAD_EXPIRY_SECONDS)}
            for target in targets
        ]
        return {"incremental": True, "destinations": entries, "vault_due": due}

    async def vault_due(self) -> bool:
        policy = VaultPolicy()
        for vault in self.storage.destinations.vaults():
            if await policy.wants(vault, self.data.environment_id, self.data.filename):
                return True
        return False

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
        destination = await self.storage.destinations.find(self.org_id, self.data.destination)
        if destination is None:
            raise StorageNotConfiguredError()
        return destination

    @staticmethod
    def batch(destination: Destination) -> ObjectBatch:
        return ObjectBatch(PresignService.client_for(destination))
