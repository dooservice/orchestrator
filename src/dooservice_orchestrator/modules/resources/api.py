"""What other modules read of resources: usage readings, the usage repositories, a server's capacity and
an environment's load over some days."""

from __future__ import annotations

from .advice import WorkerAdvice, WorkerAdvisor
from .capacity import AgentCapacity
from .dependencies import UsageRepositoryDep
from .load import LoadSummaries
from .repository import AgentUsageRepository, UsageRepository

__all__ = [
    "AgentCapacity",
    "AgentUsageRepository",
    "LoadSummaries",
    "UsageRepository",
    "UsageRepositoryDep",
    "WorkerAdvice",
    "WorkerAdvisor",
]
