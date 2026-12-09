from __future__ import annotations

from datetime import UTC, datetime
import logging

from dooservice_protocol import EXPORT_SUFFIX
from dooservice_s3 import ObjectBatch

from ..constants import EXPORT_KEPT
from ..domain import Destination
from ..presign import PresignService

log = logging.getLogger(__name__)


class StaleDownloads:
    def __init__(self, destination: Destination) -> None:
        self.destination = destination

    async def clear(self, dry_run: bool) -> int:
        client = PresignService.client_for(self.destination)
        cutoff = datetime.now(UTC) - EXPORT_KEPT
        try:
            listed = await client.objects()
        except Exception:
            log.exception("could not list %s to look for old downloads", self.destination.name)
            return 0
        stale = [entry.key for entry in listed if entry.key.endswith(EXPORT_SUFFIX) and entry.modified < cutoff]
        if stale and not dry_run:
            await ObjectBatch(client).removed(stale)
        return len(stale)
