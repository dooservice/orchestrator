"""How many workers production needs, from its last two weeks hour by hour, and why."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import uuid

import msgspec

from dooservice_protocol import EnvironmentMode

from .capacity import OdooMemory
from .constants import (
    ADVICE_BUSY_CPU_PERCENT,
    ADVICE_BUSY_DAYS,
    ADVICE_BUSY_HOURS_A_DAY,
    ADVICE_BUSY_MIN_REQUESTS,
    ADVICE_DAYS,
    ADVICE_IDLE_PERCENT,
    ADVICE_MEMORY_PERCENT,
    ADVICE_MIN_DAYS,
    ADVICE_SLOW_MS,
    MB_PER_GB,
    WORKER_TIERS,
)
from .models import UsageCurrentModel, UsageHourlyModel


class AdviceReason(StrEnum):
    SLOW_AND_BUSY = "slow_and_busy"
    MEMORY = "memory"
    IDLE = "idle"
    FINE = "fine"
    LITTLE_DATA = "little_data"


class WorkerAdvice(msgspec.Struct, frozen=True):
    """`figures` back the reason: busy days and hours, the memory peak in percent and kills, or the
    busiest hour's CPU in percent of one core."""

    current: int
    suggested: int
    reason: AdviceReason
    figures: dict[str, int] = msgspec.field(default_factory=dict)

    @property
    def changes(self) -> bool:
        return self.suggested != self.current


class WorkerAdvisor:
    async def of(self, project_id: uuid.UUID, current: int) -> WorkerAdvice:
        production = await UsageCurrentModel.get_or_none(project_id=project_id, mode=str(EnvironmentMode.PRODUCTION))
        if production is None:
            return WorkerAdvice(current, current, AdviceReason.LITTLE_DATA)
        since = datetime.now(UTC) - timedelta(days=ADVICE_DAYS)
        hours = await UsageHourlyModel.filter(environment_id=production.environment_id, hour__gte=since)
        return self.judged(current, hours)

    def judged(self, current: int, hours: list[UsageHourlyModel]) -> WorkerAdvice:
        """Memory before slowness, since a kill cuts everybody off; a tier down only when nothing pressed."""
        if len({hour.hour.date() for hour in hours}) < ADVICE_MIN_DAYS:
            return WorkerAdvice(current, current, AdviceReason.LITTLE_DATA)
        up = self.tier_above(current)
        kills = sum(hour.out_of_memory for hour in hours)
        peak = max(
            (hour.memory_peak_bytes * 100 / hour.memory_limit_bytes for hour in hours if hour.memory_limit_bytes),
            default=0,
        )
        if up and (kills or peak >= ADVICE_MEMORY_PERCENT):
            return WorkerAdvice(current, up, AdviceReason.MEMORY, {"percent": round(peak), "kills": kills})
        busy = Counter(hour.hour.date() for hour in hours if self.busy(hour, current))
        busy_days = [day for day, count in busy.items() if count > ADVICE_BUSY_HOURS_A_DAY]
        if up and len(busy_days) >= ADVICE_BUSY_DAYS:
            figures = {"days": len(busy_days), "hours": sum(busy[day] for day in busy_days)}
            return WorkerAdvice(current, up, AdviceReason.SLOW_AND_BUSY, figures)
        down = self.tier_below(current)
        if down and not kills and not busy and self.idle(hours, down):
            busiest = max(self.cpu(hour) for hour in hours)
            return WorkerAdvice(current, down, AdviceReason.IDLE, {"cpu": round(busiest)})
        return WorkerAdvice(current, current, AdviceReason.FINE)

    def busy(self, hour: UsageHourlyModel, workers: int) -> bool:
        return (
            hour.requests >= ADVICE_BUSY_MIN_REQUESTS
            and hour.p95_ms > ADVICE_SLOW_MS
            and self.cpu(hour) >= ADVICE_BUSY_CPU_PERCENT * max(workers, 1)
        )

    def idle(self, hours: list[UsageHourlyModel], down: int) -> bool:
        share = ADVICE_IDLE_PERCENT / 100
        memory = OdooMemory.ceiling_gb(down) * MB_PER_GB * 1024**2 * share
        return all(self.cpu(hour) < 100 * down * share and hour.memory_peak_bytes < memory for hour in hours)

    @staticmethod
    def cpu(hour: UsageHourlyModel) -> float:
        return hour.cpu_sum / hour.samples if hour.samples else 0.0

    @staticmethod
    def tier_above(workers: int) -> int | None:
        return next((tier for tier in WORKER_TIERS if tier > workers), None)

    @staticmethod
    def tier_below(workers: int) -> int | None:
        return next((tier for tier in reversed(WORKER_TIERS) if tier < workers), None)
