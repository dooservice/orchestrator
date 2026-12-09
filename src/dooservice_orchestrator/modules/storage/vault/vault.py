"""Which backups also go to the vault: the first nightly one of each week.

Nothing deletes from the vault; its bucket locks copies and expires them itself, so only
a few may go there.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..backup_name import BackupName
from ..domain import Destination
from ..models import BackupCopyModel, CopyState


class VaultPolicy:
    @staticmethod
    def week_started(now: datetime) -> datetime:
        midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight - timedelta(days=midnight.weekday())

    async def wants(self, vault: Destination, environment_id: str, filename: str) -> bool:
        if not BackupName(filename).nightly:
            return False
        return not await BackupCopyModel.filter(
            environment_id=environment_id,
            destination=vault.name,
            state=str(CopyState.STORED),
            created_at__gte=self.week_started(datetime.now(UTC)),
        ).exists()
