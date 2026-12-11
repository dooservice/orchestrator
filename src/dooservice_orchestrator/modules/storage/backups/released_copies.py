"""Removes the copies of environments deleted a month ago. Vault copies expire by themselves."""

from __future__ import annotations

from datetime import datetime
import logging

from ..constants import RELEASED_COPIES_KEPT
from ..errors import CopiesNotRemovedError
from ..models import BackupCopyModel
from ..service import BackupStorage

log = logging.getLogger(__name__)


class ReleasedCopies:
    def __init__(self, storage: BackupStorage) -> None:
        self.storage = storage

    async def run(self, now: datetime) -> int:
        released = await BackupCopyModel.filter(released_at__lt=now - RELEASED_COPIES_KEPT).values_list(
            "org_id", "backup_id"
        )
        removed = 0
        for org_id, backup_id in set(released):
            try:
                removed += len(await self.storage.forget_backup(org_id, backup_id))
            except CopiesNotRemovedError:
                log.warning("could not remove the copies of backup %s, whose environment was deleted", backup_id)
        return removed
