from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec

from dooservice_orchestrator.modules.access.domain import Permission


class GrantLevel(StrEnum):
    """How far a grant reaches, each level holding the ones before it: reading what the panel
    shows, working in development and staging, then proposing what a person approves in
    production."""

    READ = "read"
    WORK = "work"
    PROPOSE = "propose"

    @property
    def rank(self) -> int:
        return list(GrantLevel).index(self)


class Grant(msgspec.Struct, frozen=True):
    """What one person let one agent do: in one organization, on the projects they chose."""

    id: uuid.UUID
    client_id: str
    client_name: str
    user_id: uuid.UUID
    org_id: uuid.UUID
    project_ids: tuple[uuid.UUID, ...]
    level: GrantLevel
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None

    @property
    def live(self) -> bool:
        return self.revoked_at is None

    def reaches(self, level: GrantLevel) -> bool:
        return self.level.rank >= level.rank

    def covers(self, project_id: uuid.UUID) -> bool:
        return project_id in self.project_ids


class ProposalAction(StrEnum):
    """What an agent may ask to do to production; the permission is the one the panel asks for."""

    RESTORE = "restore"
    ROLLBACK = "rollback"
    REBUILD = "rebuild"
    RESIZE = "resize"

    @property
    def permission(self) -> Permission:
        """What it asks of whoever proposes it and whoever approves it, as the panel's button does."""
        if self is ProposalAction.RESTORE:
            return Permission.BACKUP_RESTORE
        if self is ProposalAction.ROLLBACK:
            return Permission.DEPLOYMENT_ROLLBACK
        if self is ProposalAction.RESIZE:
            return Permission.PROJECT_UPDATE
        return Permission.ENVIRONMENT_OPERATE


class ProposalState(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class Proposal(msgspec.Struct, frozen=True):
    """An action on production an agent asked for, waiting for a person to decide it."""

    id: uuid.UUID
    grant_id: uuid.UUID
    client_name: str
    requested_by: uuid.UUID
    org_id: uuid.UUID
    project_id: uuid.UUID
    environment_id: str
    action: ProposalAction
    reason: str
    backup_id: str
    revision: int | None
    state: ProposalState
    created_at: datetime
    expires_at: datetime
    decided_by: uuid.UUID | None = None
    decided_at: datetime | None = None
    job_id: uuid.UUID | None = None
    workers: int | None = None
