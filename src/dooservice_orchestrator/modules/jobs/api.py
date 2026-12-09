"""What other modules use of jobs: sending one, reading them, and failing what a server lost."""

from __future__ import annotations

from .dependencies import JobDispatcherDep
from .failures import FailedCreations
from .repository import JobRepository
from .service import JobDispatcher

__all__ = [
    "FailedCreations",
    "JobDispatcher",
    "JobDispatcherDep",
    "JobRepository",
]
