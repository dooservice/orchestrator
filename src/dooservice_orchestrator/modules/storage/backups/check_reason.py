"""Why a restore test did not prove a backup, as one of a few reasons the panel words itself.

The server sends psql's own output, which is for debugging, not for end users.
"""

from __future__ import annotations

from enum import StrEnum

from ..constants import UNANSWERED_PREFIX
from ..models import BackupCheckModel


class CheckReason(StrEnum):
    NONE = ""
    NO_ROOM = "no_room"
    NOTHING = "nothing"
    CONNECTION = "connection"
    RESTORE_ERRORS = "restore_errors"
    INCOMPLETE = "incomplete"
    UNANSWERED = "unanswered"

    @classmethod
    def of(cls, check: BackupCheckModel) -> CheckReason:
        if check.ok:
            return cls.NONE
        if check.skipped:
            return cls.NO_ROOM if check.skipped.startswith("needs") else cls.NOTHING
        if check.detail.startswith(UNANSWERED_PREFIX):
            return cls.UNANSWERED
        if "could not connect" in check.detail or "connection to server" in check.detail:
            return cls.CONNECTION
        if cls.errors(check.detail) > 0:
            return cls.RESTORE_ERRORS
        return cls.INCOMPLETE

    @staticmethod
    def errors(detail: str) -> int:
        for line in detail.splitlines():
            key, _, value = line.strip().partition("=")
            if key == "errors" and value.strip().isdigit():
                return int(value)
        return 0
