from __future__ import annotations

from typing import Protocol

from .domain import UserId


class MembershipPort(Protocol):
    """Organization membership as identity needs it; provided by the orgs module so identity never imports it."""

    async def sole_owner_org_ids(self, user_id: UserId) -> list[str]: ...

    async def remove_user_everywhere(self, user_id: UserId) -> list[str]: ...

    async def announce_removed(self, org_ids: list[str]) -> None: ...


class AttemptLimits(Protocol):
    """How many times something may be tried in a window, per key, counted alike by every
    replica; raises `TooManyAttemptsError` past the limit. Provided by identity."""

    async def admit(self, key: str, limit: int, window: float) -> None: ...
