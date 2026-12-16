"""What other modules read of resources: usage readings, the usage repositories, a server's capacity and
an environment's load over some days."""

from __future__ import annotations

from .advice import WorkerAdvice, WorkerAdvisor
from .capacity import AgentCapacity
from .dependencies import UsageRepositoryDep
from .domain import WorkerChangeTime
from .load import LoadHistory, LoadSummaries
from .repository import AgentUsageRepository, UsageRepository
from .service import ProjectResources

__all__ = [
    "AgentCapacity",
    "AgentUsageRepository",
    "LoadHistory",
    "LoadSummaries",
    "ProjectResources",
    "UsageRepository",
    "UsageRepositoryDep",
    "WorkerAdvice",
    "WorkerAdvisor",
    "WorkerChangeTime",
]
