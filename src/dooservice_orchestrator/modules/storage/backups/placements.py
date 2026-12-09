"""Where each backup of an environment is kept off its server, as the panel lists it.

Read from the copies on file, never from the buckets, so the screen never waits on a provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from tortoise.functions import Count, Max

from ..destinations import StorageDestinations
from ..domain import BackupPlace, Destination
from ..models import BackupCopyModel, CopyState
from ..vault.vault import VaultPolicy
from .check_reason import CheckReason
from .check_rows import CheckRows


class BackupPlacements:
    def __init__(self, destinations: StorageDestinations) -> None:
        self.destinations = destinations

    async def of(self, org_id: uuid.UUID, environment_id: str) -> dict[str, list[dict]]:
        named = {destination.name: destination for destination in await self.destinations.anywhere_for(org_id)}
        rows = await BackupCopyModel.filter(
            org_id=org_id, environment_id=environment_id, state=str(CopyState.STORED)
        ).order_by("created_at")
        found: dict[str, list[dict]] = {}
        for row in rows:
            found.setdefault(row.backup_id, []).append(self.placed(named.get(row.destination), row.created_at))
        return found

    @staticmethod
    def placed(destination: Destination | None, stored_at: datetime) -> dict:
        if destination is None:
            return {"place": BackupPlace.PRIMARY, "area": "", "stored_at": stored_at.isoformat()}
        place = (
            BackupPlace.VAULT
            if destination.vault
            else BackupPlace.OWN
            if destination.owned_by_customer
            else BackupPlace.PRIMARY
        )
        entry = {"place": place, "area": destination.area, "stored_at": stored_at.isoformat()}
        if destination.vault:
            entry["locked_until"] = (stored_at + timedelta(days=destination.locked_days)).isoformat()
            entry["expires_on"] = (stored_at + timedelta(days=destination.kept_days)).isoformat()
        return entry

    @staticmethod
    async def last_check(environment_id: str) -> dict | None:
        check = await CheckRows.latest(environment_id)
        if check is None:
            return None
        return {
            "checked_at": check.checked_at.isoformat(),
            "ok": check.ok,
            "skipped": check.skipped,
            "tables": check.tables,
            "users": check.users,
            "reason": CheckReason.of(check),
        }

    @staticmethod
    async def held(org_id: uuid.UUID) -> dict[str, tuple[int, datetime | None]]:
        rows = (
            await BackupCopyModel.filter(org_id=org_id, state=str(CopyState.STORED))
            .group_by("destination")
            .annotate(copies=Count("id"), newest=Max("created_at"))
            .values("destination", "copies", "newest")
        )
        return {str(row["destination"]): (int(row["copies"]), BackupPlacements.moment(row["newest"])) for row in rows}

    @staticmethod
    def moment(value: datetime | str | None) -> datetime | None:
        """A column aggregate comes back as text from SQLite and as a datetime elsewhere."""
        if value is None or isinstance(value, datetime):
            return value
        when = datetime.fromisoformat(value)
        return when if when.tzinfo else when.replace(tzinfo=UTC)

    async def vault_of(self, org_id: uuid.UUID, used: dict[str, dict[str, int]]) -> dict | None:
        """The next copy is next week's when this week's is already there, else the next nightly backup's."""
        vault = next(iter(self.destinations.vaults()), None)
        if vault is None:
            return None
        copies, newest = (await self.held(org_id)).get(vault.name, (0, None))
        week = VaultPolicy.week_started(datetime.now(UTC))
        upcoming = week + timedelta(days=7) if newest is not None and newest >= week else None
        return {
            "area": vault.area,
            "used_bytes": sum(used.get(vault.name, {}).values()),
            "copies": copies,
            "last_copy_at": newest.isoformat() if newest else None,
            "next_copy_on": upcoming.date().isoformat() if upcoming else None,
            "kept_days": vault.kept_days,
            "locked_days": vault.locked_days,
        }
