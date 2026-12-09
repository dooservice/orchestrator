"""Zip download of a backup kept as a dump and a file list, built on request.

The agent uploads it beside the backup under the same key with another ending. It is
never on file as a copy, and the daily sweep deletes it a day later.
"""

from __future__ import annotations

import uuid

from dooservice_protocol import ARCHIVE_SUFFIX

from ..domain import Destination
from ..errors import NothingToExportError
from ..filestore_keys import FilestoreKeys
from ..service import BackupStorage


class BackupExports:
    def __init__(self, storage: BackupStorage) -> None:
        self.storage = storage

    async def source(self, org_id: uuid.UUID, backup_id: str) -> tuple[Destination, str]:
        named = {entry.name: entry for entry in await self.storage.destinations.anywhere_for(org_id)}
        for copy in await self.storage.copies.stored_copies(backup_id, org_id):
            destination = named.get(copy.destination)
            if destination is not None and not destination.vault and copy.object_key.endswith(ARCHIVE_SUFFIX):
                return destination, FilestoreKeys.export_of(copy.object_key)
        raise NothingToExportError(backup_id)

    async def kept_as_archive(self, org_id: uuid.UUID, backup_id: str) -> bool:
        try:
            await self.source(org_id, backup_id)
        except NothingToExportError:
            return False
        return True

    async def plan(self, org_id: uuid.UUID, backup_id: str, file_size: int) -> dict:
        destination, key = await self.source(org_id, backup_id)
        return await self.storage.presign.sign_upload(destination, key, file_size)

    async def confirm(self, org_id: uuid.UUID, backup_id: str, upload_id: str, parts: list[dict]) -> None:
        destination, key = await self.source(org_id, backup_id)
        await self.storage.presign.complete_upload(destination, key, upload_id, parts)

    async def link(self, org_id: uuid.UUID, backup_id: str, expires_in: int) -> str:
        destination, key = await self.source(org_id, backup_id)
        client = self.storage.presign.client_for(destination)
        if not await client.exists(key):
            return ""
        return await self.storage.presign.sign_download(destination, key, expires_in)

    async def forget(self, org_id: uuid.UUID, backup_id: str) -> None:
        try:
            destination, key = await self.source(org_id, backup_id)
        except NothingToExportError:
            return
        await self.storage.presign.remove(destination, key)
