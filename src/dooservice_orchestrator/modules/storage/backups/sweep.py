"""Clearing what storage accumulates without anybody asking for it.

Unfinished multipart uploads, `pending` copies that will never complete, `failed` copies
a week on, and vault copies whose bucket has expired the object. Anything younger than a
day is left alone: part URLs last twelve hours, so it may still be uploading.
Objects with nothing on file are only counted: a database restored from an older copy
would make every newer backup look like one, so deleting them is
`backup-storage --orphans --apply`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import logging

from ..config import PlatformStorageConfig
from ..constants import ABANDONED_AFTER, FAILED_FORGOTTEN_AFTER, VAULT_EXPIRY_MARGIN
from ..destinations import StorageDestinations
from ..exports.stale_downloads import StaleDownloads
from ..models import CopyState
from ..presign import PresignService
from ..repository import BackupCopyRepository, OrgStorageRepository
from .copy_queries import CopyQueries
from .orphans import OrphanScan

log = logging.getLogger(__name__)


@dataclass
class Sweep:
    dry_run: bool = True
    aborted: int = 0
    settled: int = 0
    forgotten: int = 0
    expired: int = 0
    orphans: int = 0
    downloads: int = 0

    def summary(self) -> str:
        verb = "would clear" if self.dry_run else "cleared"
        return (
            f"{verb} {self.aborted} unfinished uploads, {self.settled} pending copies, {self.forgotten} failed"
            f" copies, {self.expired} expired vault copies and {self.downloads} old downloads;"
            f" {self.orphans} objects have nothing on file"
        )


class UploadSweep:
    def __init__(self, config: PlatformStorageConfig, copies: BackupCopyRepository) -> None:
        self.destinations = StorageDestinations(config, OrgStorageRepository()).configured()
        self.copies = copies

    async def run(self, dry_run: bool = True) -> Sweep:
        outcome = Sweep(dry_run=dry_run)
        now = datetime.now(UTC)
        for destination in self.destinations:
            client = PresignService.client_for(destination)
            for upload in await client.open_multipart_uploads():
                if upload.started > now - ABANDONED_AFTER:
                    continue
                outcome.aborted += 1
                if not dry_run:
                    await client.abort_multipart_upload(upload.key, upload.upload_id)
            if destination.vault:
                outcome.expired += await self.expire(destination.name, destination.kept_days, now, dry_run)
            else:
                outcome.orphans += len(await OrphanScan(destination).found())
                outcome.downloads += await StaleDownloads(destination).clear(dry_run)
        for copy in await self.copies.waiting_since_before(now - ABANDONED_AFTER):
            outcome.settled += 1
            if not dry_run:
                await self.copies.settle(copy.backup_id, copy.destination, CopyState.FAILED, copy.org_id)
        for copy in await CopyQueries.failed_before(now - FAILED_FORGOTTEN_AFTER):
            outcome.forgotten += 1
            if not dry_run:
                await self.copies.drop_row(copy.id)
        log.info("Storage sweep: %s", outcome.summary())
        return outcome

    async def expire(self, destination: str, kept_days: int, now: datetime, dry_run: bool) -> int:
        cutoff = now - timedelta(days=kept_days) - VAULT_EXPIRY_MARGIN
        expired = await CopyQueries.stored_in_before(destination, cutoff)
        if not dry_run:
            for copy in expired:
                await self.copies.drop_row(copy.id)
        return len(expired)
