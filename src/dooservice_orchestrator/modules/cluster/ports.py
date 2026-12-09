from __future__ import annotations

from typing import Protocol


class Leadership(Protocol):
    """Whether this replica runs the periodic work now; provided by the cluster module.
    A single replica always leads."""

    def leading(self) -> bool: ...

    def shared(self) -> bool:
        """Whether other replicas may be running, so what they all hear must be shared out."""
        ...


class LeaseStore(Protocol):
    """Somewhere replicas agree on one holder by compare-and-set; the revision returned by a
    write is what the next write must name. Each raises `LeaseTakenError` when it lost."""

    async def prepare(self) -> None: ...

    async def take(self, holder: str) -> int: ...

    async def renew(self, holder: str, revision: int) -> int: ...

    async def release(self, revision: int) -> None: ...
