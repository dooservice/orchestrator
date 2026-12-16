from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec

from .constants import AREA_OF_KIND, WARNING_KINDS


class AlertState(StrEnum):
    OPENED = "opened"
    RESOLVED = "resolved"


class AlertEvent(msgspec.Struct, frozen=True):
    """One row of a subject's alert history, `opened` or `resolved`, as other modules read it."""

    subject_id: uuid.UUID
    kind: str
    state: str
    occurred_at: datetime
    detail: str


class AlertKind(StrEnum):
    """Deliberately few: add a kind only if a person would want to be woken up for it."""

    AGENT_OFFLINE = "agent_offline"
    BACKUP_FAILED = "backup_failed"
    DISK_LOW = "disk_low"
    ENVIRONMENT_DOWN = "environment_down"
    AGENT_OUTDATED = "agent_outdated"
    AGENT_VERSION_UNKNOWN = "agent_version_unknown"
    UPDATE_FAILED = "update_failed"
    PLATFORM_STEP_FAILED = "platform_step_failed"
    PLATFORM_BEHIND = "platform_behind"
    BACKUP_NOT_OFFSITE = "backup_not_offsite"
    BACKUP_SUSPICIOUS = "backup_suspicious"
    BACKUP_GROWING = "backup_growing"
    RESTORE_TEST_FAILED = "restore_test_failed"
    ENVIRONMENT_UNSTABLE = "environment_unstable"
    INFRASTRUCTURE_DOWN = "infrastructure_down"
    SERVER_BUSY = "server_busy"
    ENVIRONMENT_ERRORS = "environment_errors"
    ENVIRONMENT_SLOW = "environment_slow"
    MEMORY_AT_LIMIT = "memory_at_limit"
    DISK_FILLING = "disk_filling"

    @property
    def severity(self) -> AlertSeverity:
        return AlertSeverity.WARNING if self.value in WARNING_KINDS else AlertSeverity.CRITICAL

    @property
    def area(self) -> AlertArea:
        """Kinds missing from `AREA_OF_KIND` are about backups."""
        return AlertArea(AREA_OF_KIND.get(self.value, "backup"))


class AlertSeverity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"


class AlertArea(StrEnum):
    SERVER = "server"
    ENVIRONMENT = "environment"
    BACKUP = "backup"
    UPDATE = "update"


class AlertScope(StrEnum):
    SERVER = "server"
    ENVIRONMENT = "environment"


class Alert(msgspec.Struct):
    scope: AlertScope
    subject_id: str
    subject: str
    agent_id: str
    kind: AlertKind
    detail: str
    project_id: uuid.UUID | None = None
    environment_id: uuid.UUID | None = None

    @property
    def identity(self) -> str:
        """What makes two detections the same problem, not what identifies a row."""
        return f"{self.subject_id}:{self.kind}"
