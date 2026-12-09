"""Restore test rows.

The newest test speaks for an environment however old: an alert closes only when a test
passes, never because an earlier verdict stopped counting.
"""

from __future__ import annotations

import uuid

from ..constants import UNANSWERED_PREFIX
from ..models import BackupCheckModel


class CheckRows:
    @staticmethod
    async def latest(environment_id: str) -> BackupCheckModel | None:
        return await BackupCheckModel.filter(environment_id=environment_id).order_by("-checked_at").first()

    @staticmethod
    def failed(check: BackupCheckModel | None) -> bool:
        """A test skipped for want of room or of a backup is not a failure."""
        return check is not None and not check.ok and not check.skipped

    @staticmethod
    async def record(environment_id: str, agent_pk: uuid.UUID, verdict: dict) -> None:
        await BackupCheckModel.create(
            environment_id=environment_id,
            agent_id=agent_pk,
            backup_id=str(verdict.get("backup_id", "")),
            ok=bool(verdict.get("ok")),
            skipped=str(verdict.get("skipped", ""))[:255],
            detail=str(verdict.get("detail", ""))[:512],
            tables=int(verdict.get("tables", 0)),
            users=int(verdict.get("users", 0)),
        )

    @staticmethod
    async def unanswered(environment_id: str, agent_pk: uuid.UUID, error: Exception) -> None:
        """A test that never came back counts as failed and is tried again first."""
        detail = f"{UNANSWERED_PREFIX}{error!r}"[:512]
        await BackupCheckModel.create(environment_id=environment_id, agent_id=agent_pk, ok=False, detail=detail)
