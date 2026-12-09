from __future__ import annotations

import uuid

import msgspec

from dooservice_protocol import CollectorTrigger, Removed

from .constants import RUNS_KEPT
from .models import CollectorRunModel


class CollectorRuns:
    @staticmethod
    async def add(
        agent_pk: uuid.UUID, trigger: CollectorTrigger, removed: list[Removed], halted: str
    ) -> CollectorRunModel:
        run = await CollectorRunModel.create(
            agent_pk=agent_pk,
            trigger=str(trigger),
            halted=halted,
            removed=msgspec.to_builtins(removed),
            freed_bytes=sum(item.freed_bytes for item in removed),
        )
        old = await CollectorRunModel.filter(agent_pk=agent_pk).offset(RUNS_KEPT).values_list("id", flat=True)
        if old:
            await CollectorRunModel.filter(id__in=list(old)).delete()
        return run

    @staticmethod
    async def recent(agent_pk: uuid.UUID) -> list[CollectorRunModel]:
        return await CollectorRunModel.filter(agent_pk=agent_pk).limit(RUNS_KEPT)

    @staticmethod
    async def forget(agent_pk: uuid.UUID) -> None:
        await CollectorRunModel.filter(agent_pk=agent_pk).delete()
