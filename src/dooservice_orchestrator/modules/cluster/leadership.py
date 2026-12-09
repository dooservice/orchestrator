"""Exactly one replica runs the periodic work: the one holding a lease it keeps renewing."""

from __future__ import annotations

from collections.abc import Callable
import logging
import time

from dooservice_kernel.periodic import Periodic

from .constants import RENEWALS_PER_LEASE, TRUSTED_SHARE_OF_LEASE
from .domain import EveryReplica
from .errors import LeaseTakenError, LeaseUnreachableError
from .ports import LeaseStore

log = logging.getLogger(__name__)


class SoleReplica:
    """The cluster is off: this process is the only one, and it always leads."""

    def leading(self) -> bool:
        return True

    def shared(self) -> bool:
        return False


class LeaseLeadership(EveryReplica, Periodic):
    """Every replica runs this loop; the one whose write of the lease succeeded leads.

    The leader renews several times per lease and stops trusting its leadership well before
    the lease could expire unrenewed, so a leader cut off from NATS stops acting before
    another can take over. A replica that is not leading tries to take the lease at each turn,
    which succeeds once the old one expired or was released on a clean stop.
    """

    def __init__(
        self,
        store: LeaseStore,
        holder: str,
        lease_seconds: int,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.store = store
        self.holder = holder
        self.lease_seconds = lease_seconds
        self.clock = clock or time.monotonic
        self.revision: int | None = None
        self.renewed_at = float("-inf")
        super().__init__("leader lease", self.turn, every=lease_seconds / RENEWALS_PER_LEASE, jitter=0)

    def shared(self) -> bool:
        return True

    def leading(self) -> bool:
        trusted_for = self.lease_seconds * TRUSTED_SHARE_OF_LEASE
        return self.revision is not None and self.clock() - self.renewed_at < trusted_for

    async def turn(self) -> None:
        moment = self.clock()
        was_leading = self.leading()
        try:
            if self.revision is None:
                self.revision = await self.store.take(self.holder)
            else:
                self.revision = await self.store.renew(self.holder, self.revision)
        except LeaseTakenError:
            self.revision = None
        else:
            self.renewed_at = moment
        if self.leading() and not was_leading:
            log.info("%s leads the periodic work", self.holder)
        if was_leading and not self.leading():
            log.warning("%s no longer leads the periodic work", self.holder)

    async def start(self) -> None:
        """The first turn is taken before the boot goes on: an identity that may not write the
        lease would otherwise leave every replica without a leader, and nothing periodic would run."""
        try:
            await self.store.prepare()
            await self.turn()
        except Exception as unreachable:
            raise LeaseUnreachableError(self.holder) from unreachable
        await super().start()

    async def stop(self) -> None:
        """A clean stop hands the lease over at once instead of letting it expire."""
        await super().stop()
        if self.revision is not None:
            revision, self.revision = self.revision, None
            try:
                await self.store.release(revision)
            except Exception:
                log.warning("%s could not release the lease; it expires on its own", self.holder, exc_info=True)
