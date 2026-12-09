"""Daily weight of each environment's stored copies.

Retention keeps a fixed set of copies, so the weight should follow the database; a
figure from a week ago tells real growth or copies not being let go apart from noise.
Only platform locations count, not the vault.
"""

from __future__ import annotations

from datetime import date, timedelta

from ..constants import COMPARED_WITH_DAYS
from ..destinations import StorageDestinations
from ..models import StorageFigureModel
from .copy_queries import CopyQueries


class StorageFigures:
    def __init__(self, destinations: StorageDestinations) -> None:
        self.destinations = destinations

    async def record(self, today: date) -> int:
        names = [destination.name for destination in self.destinations.platform_destinations()]
        by_environment = await CopyQueries.stored_by_environment(names)
        for environment_id, copies in by_environment.items():
            await StorageFigureModel.update_or_create(
                environment_id=environment_id,
                day=today,
                defaults={"org_id": copies[0].org_id, "stored_bytes": sum(copy.size_bytes for copy in copies)},
            )
        return len(by_environment)

    @staticmethod
    async def then_and_now(environment_id: str, today: date) -> tuple[int, int] | None:
        rows = await StorageFigureModel.filter(
            environment_id=environment_id, day__in=[today - timedelta(days=COMPARED_WITH_DAYS), today]
        ).order_by("day")
        if len(rows) != 2:
            return None
        return rows[0].stored_bytes, rows[1].stored_bytes
