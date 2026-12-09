"""Objects in a bucket that nothing on file points at.

Only ones at least a week old, so a just-closed upload is never one. The sweep only
reports them; `remove` is run by an operator, because a database restored from an older
copy would make every newer backup look like an orphan.
"""

from __future__ import annotations

from datetime import UTC, datetime
import logging

from dooservice_s3 import StoredObject

from ..constants import ORPHAN_AFTER
from ..domain import Destination
from ..filestore_keys import FilestoreKeys
from ..presign import PresignService
from .copy_queries import CopyQueries

log = logging.getLogger(__name__)


class OrphanScan:
    def __init__(self, destination: Destination) -> None:
        self.destination = destination

    async def found(self) -> list[StoredObject]:
        cutoff = datetime.now(UTC) - ORPHAN_AFTER
        try:
            listed = await PresignService.client_for(self.destination).objects()
        except Exception:
            log.exception("could not list %s to look for orphans", self.destination.name)
            return []
        known = await CopyQueries.keys_in(self.destination.name)
        return [
            entry
            for entry in listed
            if entry.key not in known and entry.modified < cutoff and not FilestoreKeys.kept_apart(entry.key)
        ]

    async def remove(self) -> tuple[int, int]:
        client = PresignService.client_for(self.destination)
        removed = freed = 0
        for entry in await self.found():
            await client.delete(entry.key)
            removed += 1
            freed += entry.size
        log.warning("removed %d orphaned objects (%d bytes) from %s", removed, freed, self.destination.name)
        return removed, freed
