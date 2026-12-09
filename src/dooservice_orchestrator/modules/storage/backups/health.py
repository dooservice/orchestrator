"""Facts about an environment's backups that alerts are decided from.

Handed over as plain values so the alert detector stays a pure function.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
import uuid

import msgspec

from dooservice_protocol import JUDGED_FROM_BYTES, SUSPICIOUS_RATIO

from ..backup_name import BackupName
from ..destinations import StorageDestinations
from ..models import BackupCopyModel
from .check_reason import CheckReason
from .check_rows import CheckRows
from .copy_queries import CopyQueries
from .figures import StorageFigures


class EnvironmentBackups(msgspec.Struct):
    environment_id: str
    offsite_expected: bool = False
    newest_stored_at: datetime | None = None
    newest_bytes: int = 0
    previous_bytes: int = 0
    week_ago_bytes: int | None = None
    stored_bytes: int | None = None
    check_failed: bool = False
    check_detail: str = ""
    check_reason: str = ""

    @property
    def suspicious(self) -> bool:
        return self.previous_bytes >= JUDGED_FROM_BYTES and self.newest_bytes < self.previous_bytes * SUSPICIOUS_RATIO


class BackupHealth:
    def __init__(self, destinations: StorageDestinations) -> None:
        self.destinations = destinations

    async def of(self, environments: list[tuple[str, uuid.UUID]]) -> dict[str, EnvironmentBackups]:
        names = [destination.name for destination in self.destinations.platform_destinations()]
        stored = await CopyQueries.stored_by_environment(names)
        today = datetime.now(UTC).date()
        found: dict[str, EnvironmentBackups] = {}
        leaves: dict[uuid.UUID, bool] = {}
        for environment_id, org_id in environments:
            if org_id not in leaves:
                writing = await self.destinations.for_writing(org_id)
                leaves[org_id] = any(not destination.owned_by_customer for destination in writing)
            facts = EnvironmentBackups(environment_id, leaves[org_id])
            self.read_copies(facts, stored.get(environment_id, []))
            await self.read_figures(facts, today)
            await self.read_check(facts)
            found[environment_id] = facts
        return found

    @staticmethod
    def read_copies(facts: EnvironmentBackups, copies: list[BackupCopyModel]) -> None:
        if not copies:
            return
        newest = copies[-1]
        facts.newest_stored_at = newest.created_at
        facts.newest_bytes = newest.size_bytes
        family = BackupName(newest.object_key).family
        earlier = [copy for copy in copies[:-1] if BackupName(copy.object_key).family == family]
        facts.previous_bytes = earlier[-1].size_bytes if earlier else 0

    @staticmethod
    async def read_figures(facts: EnvironmentBackups, today: date) -> None:
        figures = await StorageFigures.then_and_now(facts.environment_id, today)
        if figures is not None:
            facts.week_ago_bytes, facts.stored_bytes = figures

    @staticmethod
    async def read_check(facts: EnvironmentBackups) -> None:
        last = await CheckRows.latest(facts.environment_id)
        if last is not None and CheckRows.failed(last):
            facts.check_failed = True
            facts.check_detail = last.detail
            facts.check_reason = str(CheckReason.of(last))
