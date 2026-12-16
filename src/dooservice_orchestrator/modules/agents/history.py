"""A server's load over time. The agents table keeps only the last heartbeat; the charts on a
server's page and the alert for a server under pressure need the stretch before it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time
from typing import ClassVar
import uuid

import msgspec

from .constants import DISK_PACE_MIN_DAYS, METRICS_EVERY_SECONDS, METRICS_KEPT_DAYS
from .domain import Agent
from .models import AgentMetricModel


class AgentMetric(msgspec.Struct, frozen=True):
    at: datetime
    cpu_percent: float | None
    mem_percent: float | None
    mem_used_gb: float | None
    disk_used_gb: float | None


class MetricsHistory:
    """Each replica writes when its own last write is old enough: two replicas hearing one
    server write a point each, which a chart does not notice."""

    written: ClassVar[dict[uuid.UUID, float]] = {}

    async def keep(self, agent: Agent) -> None:
        now = time.monotonic()
        if now - self.written.get(agent.id, 0.0) < METRICS_EVERY_SECONDS:
            return
        self.written[agent.id] = now
        await AgentMetricModel.create(
            id=uuid.uuid4(),
            agent_id=agent.id,
            at=datetime.now(UTC),
            cpu_percent=agent.cpu_percent,
            mem_percent=agent.mem_percent,
            mem_used_gb=agent.mem_used_gb,
            disk_used_gb=agent.disk_used_gb,
        )

    @staticmethod
    async def since(agent_pk: uuid.UUID, since: datetime) -> list[AgentMetric]:
        rows = await AgentMetricModel.filter(agent_id=agent_pk, at__gte=since).order_by("at")
        return [
            AgentMetric(
                at=row.at,
                cpu_percent=row.cpu_percent,
                mem_percent=row.mem_percent,
                mem_used_gb=row.mem_used_gb,
                disk_used_gb=row.disk_used_gb,
            )
            for row in rows
        ]

    @staticmethod
    async def prune() -> int:
        cutoff = datetime.now(UTC) - timedelta(days=METRICS_KEPT_DAYS)
        return await AgentMetricModel.filter(at__lt=cutoff).delete()


class DiskPace:
    """How fast a server's disk fills, from its history."""

    @staticmethod
    def per_day_gb(points: list[AgentMetric]) -> float:
        """Zero on a history shorter than `DISK_PACE_MIN_DAYS`, and on a disk that is not growing."""
        known = [point for point in points if point.disk_used_gb is not None]
        if len(known) < 2:
            return 0.0
        days = (known[-1].at - known[0].at).total_seconds() / 86400
        if days < DISK_PACE_MIN_DAYS:
            return 0.0
        return max(((known[-1].disk_used_gb or 0) - (known[0].disk_used_gb or 0)) / days, 0.0)

    @classmethod
    def days_left(cls, agent: Agent, points: list[AgentMetric]) -> float | None:
        """None when it is not filling, or its size is unknown."""
        per_day = cls.per_day_gb(points)
        if not per_day or not agent.disk_total_gb or agent.disk_used_gb is None:
            return None
        return (agent.disk_total_gb - agent.disk_used_gb) / per_day
