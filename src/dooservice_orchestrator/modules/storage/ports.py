from __future__ import annotations

from typing import Protocol
import uuid


class BackupLocationsPort(Protocol):
    async def locations_for(self, org_id: uuid.UUID) -> int | None:
        """`None` is every location."""
        ...

    async def backup_gb_for(self, org_id: uuid.UUID) -> int | None:
        """`None` is no limit."""
        ...


class EveryLocation:
    """The default: a copy goes everywhere the platform can put one, with no limit."""

    async def locations_for(self, org_id: uuid.UUID) -> int | None:
        return None

    async def backup_gb_for(self, org_id: uuid.UUID) -> int | None:
        return None
