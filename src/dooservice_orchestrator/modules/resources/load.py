"""An environment's load over time: hours folded from heartbeats, days taken in from their hours."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
import uuid

from .constants import LOAD_PERIODS
from .domain import LoadSummary
from .models import UsageDailyModel, UsageHourlyModel


class Restarts:
    """A restart count that grew is a container Docker restarted by itself; one that fell is a
    new container, made by a deployment or a rebuild, and says nothing."""

    @staticmethod
    def grown(sample: dict, previous_count: int | None) -> int:
        if previous_count is None:
            return 0
        return max(sample.get("restart_count", 0) - previous_count, 0)


class LoadHours:
    @staticmethod
    def key(environment_id: uuid.UUID, hour: datetime) -> str:
        return f"{environment_id}:{hour.strftime('%Y%m%d%H')}"

    @classmethod
    async def folded(cls, samples: list[dict], grown: dict[uuid.UUID, int], now: datetime) -> list[UsageHourlyModel]:
        hour = now.replace(minute=0, second=0, microsecond=0)
        keys = {sample["environment_id"]: cls.key(sample["environment_id"], hour) for sample in samples}
        held = {row.id: row for row in await UsageHourlyModel.filter(id__in=list(keys.values()))}
        rows = []
        for sample in samples:
            key = keys[sample["environment_id"]]
            row = held.get(key) or UsageHourlyModel(
                id=key,
                hour=hour,
                environment_id=sample["environment_id"],
                project_id=sample["project_id"],
                org_id=sample["org_id"],
            )
            restarted = grown.get(sample["environment_id"], 0)
            row.samples += 1
            row.requests = sample["requests"]
            row.server_errors = sample["server_errors"]
            row.p95_ms = sample["p95_ms"]
            row.memory_sum_bytes += sample["memory_bytes"]
            row.memory_peak_bytes = max(row.memory_peak_bytes, sample["memory_bytes"])
            row.memory_limit_bytes = sample["memory_limit_bytes"]
            row.cpu_sum += sample["cpu_percent"]
            row.cpu_peak = max(row.cpu_peak, sample["cpu_percent"])
            row.restarts += restarted
            row.out_of_memory += restarted if sample.get("oom_killed") else 0
            row.db_bytes = sample["db_bytes"]
            row.filestore_bytes = sample["filestore_bytes"]
            rows.append(row)
        return rows


class LoadDays:
    """A day's load from its hours: requests and failures added up, the slowest hour's p95, the
    memory peak, the mean CPU, and the restarts."""

    @classmethod
    async def run(cls) -> None:
        await cls.roll_up(datetime.now(UTC))

    @classmethod
    async def roll_up(cls, now: datetime) -> int:
        today = now.date()
        since = datetime.combine(today - timedelta(days=1), datetime.min.time(), UTC)
        hours: dict[tuple[uuid.UUID, date], list[UsageHourlyModel]] = defaultdict(list)
        for row in await UsageHourlyModel.filter(hour__gte=since):
            hours[(row.environment_id, row.hour.date())].append(row)
        updated = 0
        for (environment_id, day), rows in hours.items():
            samples = sum(row.samples for row in rows) or 1
            updated += await UsageDailyModel.filter(id=f"{environment_id}:{day.isoformat()}").update(
                requests=sum(row.requests for row in rows),
                server_errors=sum(row.server_errors for row in rows),
                p95_ms=max((row.p95_ms for row in rows if row.requests), default=0),
                memory_peak_bytes=max(row.memory_peak_bytes for row in rows),
                cpu_mean=sum(row.cpu_sum for row in rows) / samples,
                restarts=sum(row.restarts for row in rows),
                out_of_memory=sum(row.out_of_memory for row in rows),
            )
        return updated


class LoadPoint:
    """One point of an environment's chart, the same whether it is an hour or a day."""

    @staticmethod
    def of_hour(row: UsageHourlyModel) -> dict:
        return {
            "at": row.hour.isoformat(),
            "requests": row.requests,
            "server_errors": row.server_errors,
            "p95_ms": row.p95_ms,
            "memory_peak_bytes": row.memory_peak_bytes,
            "cpu_mean": row.cpu_sum / row.samples if row.samples else 0.0,
            "restarts": row.restarts,
            "out_of_memory": row.out_of_memory,
            "database_bytes": row.db_bytes,
            "filestore_bytes": row.filestore_bytes,
        }

    @staticmethod
    def of_day(row: UsageDailyModel) -> dict:
        return {
            "at": row.day.isoformat(),
            "requests": row.requests,
            "server_errors": row.server_errors,
            "p95_ms": row.p95_ms,
            "memory_peak_bytes": row.memory_peak_bytes,
            "cpu_mean": row.cpu_mean,
            "restarts": row.restarts,
            "out_of_memory": row.out_of_memory,
            "database_bytes": row.db_bytes,
            "filestore_bytes": row.filestore_bytes,
        }


class LoadHistory:
    @staticmethod
    async def of(project_id: uuid.UUID, environment_id: uuid.UUID, period: str) -> list[dict]:
        """Only the project's own rows, so another project's environment reads as empty."""
        span, hourly = LOAD_PERIODS[period]
        since = datetime.now(UTC) - span
        owned = {"project_id": project_id, "environment_id": environment_id}
        if hourly:
            rows = await UsageHourlyModel.filter(**owned, hour__gte=since).order_by("hour")
            return [LoadPoint.of_hour(row) for row in rows]
        days = await UsageDailyModel.filter(**owned, day__gte=since.date()).order_by("day")
        return [LoadPoint.of_day(row) for row in days]


class LoadSummaries:
    @staticmethod
    async def of(environment_ids: list[uuid.UUID], first: date, last: date) -> dict[uuid.UUID, LoadSummary]:
        """Each environment's days from `first` to `last`, both counted; one with no day there is left out."""
        days: dict[uuid.UUID, list[UsageDailyModel]] = defaultdict(list)
        rows = UsageDailyModel.filter(environment_id__in=environment_ids, day__gte=first, day__lte=last)
        for row in await rows.order_by("day"):
            days[row.environment_id].append(row)
        return {environment_id: LoadSummaries.summed(environment_id, rows) for environment_id, rows in days.items()}

    @staticmethod
    def summed(environment_id: uuid.UUID, rows: list[UsageDailyModel]) -> LoadSummary:
        return LoadSummary(
            environment_id=environment_id,
            days=len(rows),
            requests=sum(row.requests for row in rows),
            server_errors=sum(row.server_errors for row in rows),
            p95_ms=max(row.p95_ms for row in rows),
            memory_peak_bytes=max(row.memory_peak_bytes for row in rows),
            cpu_mean=round(sum(row.cpu_mean for row in rows) / len(rows), 1),
            restarts=sum(row.restarts for row in rows),
            out_of_memory=sum(row.out_of_memory for row in rows),
            database_bytes=rows[-1].db_bytes,
            database_growth_bytes=rows[-1].db_bytes - rows[0].db_bytes,
            filestore_bytes=rows[-1].filestore_bytes,
            filestore_growth_bytes=rows[-1].filestore_bytes - rows[0].filestore_bytes,
        )
