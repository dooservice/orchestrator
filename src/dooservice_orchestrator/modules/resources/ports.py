from __future__ import annotations

from typing import Protocol
import uuid


class WorkerPort(Protocol):
    """Implemented by environments, so this module dispatches nothing itself."""

    async def set_workers(self, project_id: uuid.UUID, workers: int) -> None: ...
