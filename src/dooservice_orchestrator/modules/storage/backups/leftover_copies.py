"""Copies of projects that no longer exist, which no server is left to delete.

A server removes the copies of what it deleted, a month on. One that lost its record of a
project, or was replaced, never asks, and they stay stored. Run by an operator. Only an
environment with no project and no reading, whose newest copy is past that month, counts;
a project in use takes a backup every night. Vault copies expire by themselves.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
import uuid

from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.resources.api import UsageRepository

from ..constants import LEFTOVER_COPIES_KEPT
from ..errors import CopiesNotRemovedError
from ..models import BackupCopyModel, CopyState
from ..service import BackupStorage
from ..vault.generations import VaultFolders

log = logging.getLogger(__name__)


@dataclass
class LeftoverEnvironment:
    environment_id: str
    project_id: uuid.UUID | None
    org_id: uuid.UUID
    name: str
    newest: datetime
    backups: set[str] = field(default_factory=set)
    size: int = 0


class LeftoverCopies:
    def __init__(self, storage: BackupStorage) -> None:
        self.storage = storage

    async def found(self, now: datetime | None = None) -> list[LeftoverEnvironment]:
        moment = now or datetime.now(UTC)
        grouped: dict[str, LeftoverEnvironment] = {}
        for copy in await BackupCopyModel.filter(state=str(CopyState.STORED)):
            entry = grouped.setdefault(
                copy.environment_id,
                LeftoverEnvironment(
                    copy.environment_id, copy.project_id, copy.org_id, self.named(copy.object_key), copy.created_at
                ),
            )
            entry.newest = max(entry.newest, copy.created_at)
            entry.backups.add(copy.backup_id)
            entry.size += copy.size_bytes
        return [entry for entry in grouped.values() if await self.is_leftover(entry, moment)]

    @staticmethod
    def named(object_key: str) -> str:
        parts = VaultFolders.unfoldered(object_key).split("/")
        return parts[2] if len(parts) > 2 else object_key

    @staticmethod
    async def is_leftover(entry: LeftoverEnvironment, now: datetime) -> bool:
        if now - entry.newest < LEFTOVER_COPIES_KEPT:
            return False
        if entry.project_id is None or await ProjectRepository().find(entry.project_id) is not None:
            return False
        return await UsageRepository.reported_as(entry.environment_id) is None

    async def remove(self, entry: LeftoverEnvironment) -> int:
        removed = 0
        for backup_id in sorted(entry.backups):
            try:
                removed += len(await self.storage.forget_backup(entry.org_id, backup_id))
            except CopiesNotRemovedError:
                log.warning("could not remove the copies of backup %s of %s", backup_id, entry.name)
        return removed
