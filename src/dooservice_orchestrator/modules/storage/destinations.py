from __future__ import annotations

import uuid

from .config import PlatformStorageConfig
from .domain import Destination
from .ports import BackupLocationsPort, EveryLocation
from .repository import OrgStorageRepository


class StorageDestinations:
    """Where a backup should be written, and where one may already be.

    Writing depends on how many locations the organization is allowed; reading and deleting
    do not, or an organization allowed fewer would keep objects nobody can download or
    remove. Its own bucket is added and never counted. An empty list is not an error: the
    agent keeps the copy on its own disk.
    """

    def __init__(
        self,
        config: PlatformStorageConfig,
        customer_storage: OrgStorageRepository,
        locations: BackupLocationsPort | None = None,
    ) -> None:
        self.config = config
        self.customer_storage = customer_storage
        self.locations = locations or EveryLocation()

    def platform_destinations(self) -> list[Destination]:
        return [entry for entry in self.configured() if not entry.vault]

    def vaults(self) -> list[Destination]:
        """The vaults written to. Never counted as a location."""
        return [entry for entry in self.configured() if entry.vault and entry.writing]

    def configured(self) -> list[Destination]:
        return [
            Destination(
                name=entry.name,
                endpoint=entry.endpoint,
                access_key=entry.access_key,
                secret_key=entry.secret_key,
                bucket=entry.bucket,
                region=entry.region,
                role=entry.role,
                kept_days=entry.kept_days,
                area=entry.area,
                locked_days=entry.locked_days,
                files_kept_days=entry.files_kept_days,
                files_locked_days=entry.files_locked_days,
                writing=entry.writing,
            )
            for entry in self.config.destinations
        ]

    async def for_writing(self, org_id: uuid.UUID) -> list[Destination]:
        """The locations allowed, plus the organization's own bucket.

        Locations are taken in configured order, which must stay stable, or backups would be
        split into incomplete sets across locations.
        """
        allowed = await self.locations.locations_for(org_id)
        ours = self.platform_destinations()
        destinations = ours if allowed is None else ours[:allowed]
        own = await self.customer_storage.destination_for(org_id)
        if own is not None:
            destinations.append(own)
        return destinations

    async def anywhere_for(self, org_id: uuid.UUID) -> list[Destination]:
        """Everywhere a copy might be, whatever is allowed today; for reading and deleting."""
        destinations = self.configured()
        own = await self.customer_storage.destination_for(org_id)
        if own is not None:
            destinations.append(own)
        return destinations

    async def find(self, org_id: uuid.UUID, name: str) -> Destination | None:
        return next((entry for entry in await self.anywhere_for(org_id) if entry.name == name), None)
