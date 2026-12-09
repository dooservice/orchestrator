from __future__ import annotations

from datetime import datetime
from typing import Literal
import uuid

from dooservice_kernel.http import Schema

from .models import CollectorRunModel


class RemovedSchema(Schema):
    kind: str
    name: str
    freed_bytes: int = 0


class CollectorRunSchema(Schema):
    id: uuid.UUID
    trigger: Literal["scheduled", "manual"]
    halted: str
    removed: list[RemovedSchema]
    freed_bytes: int
    created_at: datetime

    @classmethod
    def of(cls, run: CollectorRunModel) -> CollectorRunSchema:
        return cls(
            id=run.id,
            trigger="manual" if run.trigger == "manual" else "scheduled",
            halted=run.halted,
            removed=[RemovedSchema(**item) for item in run.removed],
            freed_bytes=run.freed_bytes,
            created_at=run.created_at,
        )


class CollectorRunsResponse(Schema):
    runs: list[CollectorRunSchema]
    freed_bytes: int


class CollectorRunResponse(Schema):
    run: CollectorRunSchema | None
