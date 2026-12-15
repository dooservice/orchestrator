from __future__ import annotations

from datetime import UTC, datetime
import logging
import uuid

from dooservice_protocol import ARCHIVE_SUFFIX, BackupOrigin, VaultCopy

from .backup_name import BackupName
from .constants import PLATFORM_LOCATION_SLOTS
from .destinations import StorageDestinations
from .domain import CustomerStorage, Destination, Location, ProjectHolding, StoredDownload
from .endpoints import PublicEndpoints
from .errors import BackupNotYoursError, CopiesNotRemovedError, StorageNotConfiguredError, UploadIncompleteError
from .models import CopyState
from .org_files import OrgFiles
from .presign import PresignService
from .repository import BackupCopyRepository, OrgStorageRepository
from .vault.generations import VaultFolders
from .vault.sealing import BackupSealing
from .vault.vault import VaultPolicy

log = logging.getLogger(__name__)


class BackupStorage:
    def __init__(
        self,
        destinations: StorageDestinations,
        presign: PresignService,
        customer_storage: OrgStorageRepository,
        copies: BackupCopyRepository,
        sealing: BackupSealing | None = None,
    ) -> None:
        self.destinations = destinations
        self.presign = presign
        self.customer_storage = customer_storage
        self.copies = copies
        self.sealing = sealing or BackupSealing()

    @staticmethod
    def object_key_for(org_id: uuid.UUID, project_name: str, environment_name: str, filename: str) -> str:
        """Organization id first, so one customer's backups stay apart and its removal is one prefix.

        The month folder lets a provider lifecycle rule act on age.
        """
        month = datetime.now(UTC).strftime("%Y-%m")
        return f"{org_id}/{project_name}/{environment_name}/{month}/{filename}"

    async def plan_upload(
        self,
        org_id: uuid.UUID,
        backup_id: str,
        environment_id: str,
        project_name: str,
        environment_name: str,
        filename: str,
        file_size: int,
        sha256: str = "",
        vault: VaultCopy = VaultCopy.WITH,
    ) -> list[dict]:
        """Sign one upload per destination, writing each row before a byte moves.

        A signed copy that never finishes leaves a `pending` row rather than nothing. An empty
        list is a complete answer. The vault is added for the first nightly backup of the week
        per environment; `vault` keeps it out or keeps only it (its zip). A dump and file list
        goes only to a vault that keeps files, and only once the agent has sent them there.
        """
        if await self.copies.held_by_other(backup_id, org_id):
            raise BackupNotYoursError(backup_id)
        writing = await self.destinations.for_writing(org_id)
        targets = [] if vault == VaultCopy.ONLY else list(writing)
        if writing and vault != VaultCopy.APART:
            policy = VaultPolicy()
            archive = BackupName(filename).ending == ARCHIVE_SUFFIX
            for place in self.destinations.vaults():
                if (place.generations or not archive) and await policy.wants(place, environment_id, filename):
                    targets.append(place)
        object_key = self.object_key_for(org_id, project_name, environment_name, filename)

        signed: list[dict] = []
        for destination in targets:
            sealed = self.sealing.seals(destination)
            key = VaultFolders.copy_key(destination, object_key)
            await self.copies.record(backup_id, environment_id, org_id, destination.name, key, sha256, sealed)
            try:
                entry = await self.presign.sign_upload(destination, key, file_size)
                if sealed:
                    entry["seal_key"] = self.sealing.key_for(org_id)
                signed.append(entry)
            except Exception:
                log.exception("could not sign an upload to %s for backup %s", destination.name, backup_id)
                await self.copies.settle(backup_id, destination.name, CopyState.FAILED, org_id)
        return signed

    async def confirm_upload(
        self,
        org_id: uuid.UUID,
        backup_id: str,
        destination_name: str,
        upload_id: str,
        parts: list[dict],
        size_bytes: int,
    ) -> None:
        """The key comes from the row, not from the agent, so a server cannot close an upload
        against a path it was never given.
        """
        destination = await self.destinations.find(org_id, destination_name)
        if destination is None:
            raise StorageNotConfiguredError()
        copy = await self.copies.find(backup_id, destination_name, org_id)
        if copy is None:
            raise StorageNotConfiguredError()
        await self.presign.complete_upload(destination, copy.object_key, upload_id, parts)
        stored = await self.presign.holds(destination, copy.object_key, size_bytes)
        if stored != size_bytes:
            await self.copies.settle(backup_id, destination_name, CopyState.FAILED, org_id)
            raise UploadIncompleteError(backup_id, stored, size_bytes)
        await self.copies.settle(backup_id, destination_name, CopyState.STORED, org_id, size_bytes)

    async def abandon_upload(self, org_id: uuid.UUID, backup_id: str, destination_name: str, upload_id: str) -> None:
        """Aborted in the bucket so sent parts stop occupying storage, and settled as failed.

        The key comes from the row: it is the one this side signed.
        """
        copy = await self.copies.find(backup_id, destination_name, org_id)
        if copy is None or copy.state != str(CopyState.PENDING):
            return
        destination = await self.destinations.find(org_id, destination_name)
        if destination is not None:
            await self.presign.abort_upload(destination, copy.object_key, upload_id)
        await self.copies.settle(backup_id, destination_name, CopyState.FAILED, org_id)

    async def download_url(self, org_id: uuid.UUID, backup_id: str, expires_in: int = 3600) -> str:
        return (await self.download(org_id, backup_id, expires_in)).url

    async def download(
        self, org_id: uuid.UUID, backup_id: str, expires_in: int = 3600, origin: str = BackupOrigin.ANY
    ) -> StoredDownload:
        """A link to the first copy actually there, and its key when it is sealed.

        Platform storage answers before a customer's bucket, and the vault last. `origin`
        keeps to the vault, or to everything but it.
        """
        stored = {copy.destination: copy for copy in await self.copies.stored_copies(backup_id, org_id)}
        if not stored:
            raise StorageNotConfiguredError()
        places = await self.destinations.anywhere_for(org_id)
        if origin in (BackupOrigin.PRIMARY, BackupOrigin.VAULT):
            places = [place for place in places if place.vault == (origin == BackupOrigin.VAULT)]
        for destination in places:
            copy = stored.get(destination.name)
            if copy is not None:
                url = await self.presign.sign_download(destination, copy.object_key, expires_in)
                key = self.sealing.key_for(org_id) if copy.sealed else ""
                return StoredDownload(url=url, object_key=copy.object_key, seal_key=key, sha256=copy.sha256)
        raise StorageNotConfiguredError()

    async def forget_backup(self, org_id: uuid.UUID, backup_id: str) -> list[str]:
        """Remove every copy of a backup, and say which destinations were touched.

        Object first, row second: a row without an object can be found and fixed, an object
        without a row is storage nobody knows is there. A destination the organization no
        longer has cannot be signed for, so its row stays. Vault copies are left alone; their
        bucket expires them. If any copy cannot be deleted the request fails, so the agent keeps
        its record and asks again.
        """
        removed: list[str] = []
        stuck: list[str] = []
        by_name = {entry.name: entry for entry in await self.destinations.anywhere_for(org_id)}
        for copy in await self.copies.list_for_backup(backup_id):
            destination = by_name.get(copy.destination)
            if destination is None:
                log.warning(
                    "backup %s still has a copy in %s, which this organization no longer reaches",
                    backup_id,
                    copy.destination,
                )
                continue
            if destination.vault:
                continue
            if not await self.presign.remove(destination, copy.object_key):
                stuck.append(copy.destination)
                continue
            await self.copies.drop_row(copy.id)
            removed.append(copy.destination)
        if stuck:
            raise CopiesNotRemovedError(backup_id, stuck)
        return removed

    async def forget_all(self, org_id: uuid.UUID) -> int:
        """Delete every copy in the platform's own locations for an organization, and say how many.

        A bucket the organization configured is theirs and is not touched. Object first and row
        second, as in `forget_backup`. Vault copies expire by themselves.
        """
        platform = self.destinations.platform_destinations()
        by_name = {destination.name: destination for destination in platform}
        removed = 0
        for copy in await self.copies.for_org_in(org_id, list(by_name)):
            if not await self.presign.remove(by_name[copy.destination], copy.object_key):
                continue
            await self.copies.drop_row(copy.id)
            removed += 1
        await OrgFiles(platform).forget(org_id)
        return removed

    async def save_customer_storage(
        self,
        org_id: uuid.UUID,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str,
        updated_by: uuid.UUID,
    ) -> CustomerStorage:
        await PublicEndpoints.ensure_public_endpoint(endpoint)
        candidate = Destination(
            name="customer",
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            bucket=bucket,
            region=region,
            owned_by_customer=True,
        )
        await self.presign.check(candidate)
        return await self.customer_storage.save(org_id, endpoint, access_key, secret_key, bucket, region, updated_by)

    async def adopt(
        self,
        org_id: uuid.UUID,
        backup_id: str,
        environment_id: str,
        destination_name: str,
        object_key: str,
        size_bytes: int,
    ) -> None:
        """Record a copy uploaded before this table existed, so it stays reachable."""
        await self.copies.record(backup_id, environment_id, org_id, destination_name, object_key)
        await self.copies.settle(backup_id, destination_name, CopyState.STORED, org_id, size_bytes)
        log.info("adopted %s into %s at %s", backup_id, destination_name, datetime.now(UTC).isoformat())

    async def locations(
        self, org_id: uuid.UUID, projects_of: dict[str, tuple[str, str]]
    ) -> tuple[list[Location], Location | None]:
        """Every platform location, built or not, allowed or not, and the own bucket."""
        held = await self.copies.bytes_by_destination(org_id)
        allowed = await self.destinations.locations.locations_for(org_id)
        built = self.destinations.platform_destinations()
        places = [
            self.location(
                position,
                built[position - 1].name if position <= len(built) else "",
                position <= len(built),
                position <= len(built) and (allowed is None or position <= allowed),
                held,
                projects_of,
            )
            for position in range(1, max(PLATFORM_LOCATION_SLOTS, len(built)) + 1)
        ]
        own = await self.customer_storage.destination_for(org_id)
        mine = self.location(0, own.name, True, True, held, projects_of) if own else None
        return places, mine

    @staticmethod
    def location(
        position: int,
        name: str,
        available: bool,
        active: bool,
        held: dict[str, dict[str, int]],
        projects_of: dict[str, tuple[str, str]],
    ) -> Location:
        by_project: dict[str, ProjectHolding] = {}
        for environment_id, used in held.get(name, {}).items() if name else ():
            project_id, project_name = projects_of.get(environment_id, ("", ""))
            if not project_id:
                continue
            holding = by_project.setdefault(project_id, ProjectHolding(project_id, project_name, 0))
            holding.used_bytes += used
        projects = sorted(by_project.values(), key=lambda holding: -holding.used_bytes)
        return Location(
            position=position,
            name=name,
            available=available,
            active=active,
            used_bytes=sum(holding.used_bytes for holding in projects),
            projects=projects,
        )
