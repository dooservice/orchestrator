"""Filestore files and downloads an organization leaves in the platform's buckets.

They are never on file as copies, so they are found by listing the organization's prefix.
"""

from __future__ import annotations

import logging
import uuid

from dooservice_s3 import ObjectBatch

from .domain import Destination
from .filestore_keys import FilestoreKeys
from .presign import PresignService

log = logging.getLogger(__name__)


class OrgFiles:
    def __init__(self, destinations: list[Destination]) -> None:
        self.destinations = [destination for destination in destinations if not destination.vault]

    async def forget(self, org_id: uuid.UUID) -> int:
        """Says how many went; what could not go waits for the next attempt."""
        removed = 0
        for destination in self.destinations:
            client = PresignService.client_for(destination)
            try:
                listed = await client.objects(prefix=f"{org_id}/")
                keys = [entry.key for entry in listed if FilestoreKeys.kept_apart(entry.key)]
                removed += len(await ObjectBatch(client).removed(keys))
            except Exception:
                log.exception("could not remove the filestore files of %s from %s", org_id, destination.name)
        return removed
