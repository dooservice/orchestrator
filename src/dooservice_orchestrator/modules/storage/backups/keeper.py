"""Daily: the sweep, the weight figures, the copies of deleted environments and the vaults'
lifecycle rules. Hourly: restore tests of servers in their Sunday window.

It wakes hourly and does what is due, so a restart only repeats what is safe to repeat.
"""

from __future__ import annotations

from collections.abc import Awaitable
from datetime import UTC, date, datetime
import logging
from typing import Protocol

from dooservice_kernel.periodic import Periodic

from ..constants import FIRST_WAKE_SECONDS, WAKE_SECONDS

log = logging.getLogger(__name__)


class Sweeping(Protocol):
    async def run(self, dry_run: bool = True) -> object: ...


class Weighing(Protocol):
    async def record(self, today: date) -> int: ...


class Testing(Protocol):
    async def run(self, now: datetime) -> int: ...


class Releasing(Protocol):
    async def run(self, now: datetime) -> int: ...


class Checking(Protocol):
    async def run(self) -> int: ...


class StorageKeeper(Periodic):
    def __init__(
        self, sweep: Sweeping, figures: Weighing, restore_tests: Testing, released: Releasing, rules: Checking
    ) -> None:
        self.sweep = sweep
        self.figures = figures
        self.restore_tests = restore_tests
        self.released = released
        self.rules = rules
        self.swept_on: date | None = None
        super().__init__("storage keeper", self.wake, every=WAKE_SECONDS, first_after=FIRST_WAKE_SECONDS)

    async def wake(self) -> None:
        await self.due(datetime.now(UTC))

    async def due(self, now: datetime) -> None:
        today = now.date()
        if self.swept_on != today:
            self.swept_on = today
            await self.attempt("sweep", self.sweep.run(dry_run=False))
            await self.attempt("figures", self.figures.record(today))
            await self.attempt("released copies", self.released.run(now))
            await self.attempt("vault rules", self.rules.run())
        await self.attempt("restore tests", self.restore_tests.run(now))

    @staticmethod
    async def attempt(what: str, step: Awaitable[object]) -> None:
        try:
            await step
        except Exception:
            log.exception("storage keeper: %s failed", what)
