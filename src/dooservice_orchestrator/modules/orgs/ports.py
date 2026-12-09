from __future__ import annotations

from typing import Protocol

from .domain import OrgId


class OrgResourcesPort(Protocol):
    """Whether an organization still holds projects or a dedicated agent; implemented by the projects module."""

    async def has_resources(self, org_id: OrgId) -> bool: ...


class OrgClosingPort(Protocol):
    """Ends what keeps running for an organization about to be deleted.

    Raises when it cannot be ended from here, and the organization stays.
    """

    async def close(self, org_id: OrgId) -> None: ...


class NothingToClose:
    """The default: nothing keeps running for an organization."""

    async def close(self, org_id: OrgId) -> None:
        return None
