from __future__ import annotations

from datetime import datetime

from ..models import BackupCopyModel, CopyState


class CopyQueries:
    @staticmethod
    async def failed_before(cutoff: datetime) -> list[BackupCopyModel]:
        return await BackupCopyModel.filter(state=str(CopyState.FAILED), updated_at__lt=cutoff)

    @staticmethod
    async def stored_in_before(destination: str, cutoff: datetime) -> list[BackupCopyModel]:
        return await BackupCopyModel.filter(destination=destination, state=str(CopyState.STORED), created_at__lt=cutoff)

    @staticmethod
    async def keys_in(destination: str) -> set[str]:
        rows = await BackupCopyModel.filter(destination=destination).values("object_key")
        return {str(row["object_key"]) for row in rows}

    @staticmethod
    async def stored_by_environment(destinations: list[str]) -> dict[str, list[BackupCopyModel]]:
        """Every stored copy in these destinations, per environment, oldest first."""
        found: dict[str, list[BackupCopyModel]] = {}
        rows = await BackupCopyModel.filter(destination__in=destinations, state=str(CopyState.STORED)).order_by(
            "created_at"
        )
        for row in rows:
            found.setdefault(row.environment_id, []).append(row)
        return found
