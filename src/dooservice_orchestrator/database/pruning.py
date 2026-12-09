from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging

from dooservice_kernel.periodic import Periodic

from .constants import PRUNE_EVERY_SECONDS, PRUNE_FIRST_AFTER_SECONDS

log = logging.getLogger(__name__)


class TablePruning(Periodic):
    def __init__(self, name: str, prune: Callable[[], Awaitable[int]]) -> None:
        self.prune = prune
        super().__init__(name, self.run, every=PRUNE_EVERY_SECONDS, first_after=PRUNE_FIRST_AFTER_SECONDS)

    async def run(self) -> int:
        removed = await self.prune()
        if removed:
            log.info("%s: %d rows taken out", self.name, removed)
        return removed
