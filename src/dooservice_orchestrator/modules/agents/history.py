"""A server's load over time. The agents table keeps only the last heartbeat; the charts on a
server's page and the alert for a server under pressure need the stretch before it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time
from typing import ClassVar
import uuid

import msgspec

from .constants import METRICS_EVERY_SECONDS, METRICS_KEPT_DAYS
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
