"""A server's maintenance window, read in its own time zone (UTC when none is set)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dooservice_transport.protocol.update_schedule import UpdateSchedule

from ..constants import SUNDAY


class QuietHours:
    @staticmethod
    def local(schedule: UpdateSchedule, now: datetime) -> datetime:
        try:
            return now.astimezone(ZoneInfo(schedule.timezone or "UTC"))
        except ZoneInfoNotFoundError:
            return now.astimezone(ZoneInfo("UTC"))

    @classmethod
    def sunday(cls, schedule: UpdateSchedule, now: datetime) -> bool:
        local = cls.local(schedule, now)
        return local.weekday() == SUNDAY and schedule.maintenance_window.contains(local.hour)
