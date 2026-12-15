from __future__ import annotations

from datetime import datetime
import time
from typing import ClassVar
import uuid

from .constants import DAILY_FIELDS, DAILY_REWRITE_SECONDS
from .models import UsageDailyModel


class UsageDays:
    """A day's row is rewritten when one of its figures moved, not on every heartbeat.

    Each replica remembers what it wrote last; a row unchanged for a while is written again,
    so one deleted underneath comes back.
    """

    written: ClassVar[dict[uuid.UUID, tuple[str, tuple, float]]] = {}

    @classmethod
    def changed(cls, samples: list[dict], now: datetime) -> list[UsageDailyModel]:
        day = now.date()
        moment = time.monotonic()
        rows = []
        for sample in samples:
            environment_id = sample["environment_id"]
            key = f"{environment_id}:{day.isoformat()}"
            figures = tuple(sample[name] for name in DAILY_FIELDS)
            last = cls.written.get(environment_id)
            if last is not None and last[:2] == (key, figures) and moment - last[2] < DAILY_REWRITE_SECONDS:
                continue
            cls.written[environment_id] = (key, figures, moment)
            fields = dict(zip(DAILY_FIELDS, figures, strict=True))
            rows.append(UsageDailyModel(id=key, day=day, environment_id=environment_id, recorded_at=now, **fields))
        return rows
