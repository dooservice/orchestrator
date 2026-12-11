"""What storage keeps of a deleted environment.

Its weights and restore tests go at once. Its copies are released and stay a month, in case the
deletion was a mistake; the keeper removes them then.
"""

from __future__ import annotations

from datetime import UTC, datetime

from .models import BackupCheckModel, BackupCopyModel, StorageFigureModel


class EnvironmentDeparture:
    @staticmethod
    async def forget(environment_ids: frozenset[str]) -> None:
        wanted = list(environment_ids)
        await StorageFigureModel.filter(environment_id__in=wanted).delete()
        await BackupCheckModel.filter(environment_id__in=wanted).delete()
        await BackupCopyModel.filter(environment_id__in=wanted, released_at__isnull=True).update(
            released_at=datetime.now(UTC)
        )
