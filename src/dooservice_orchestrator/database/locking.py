"""A critical section held across every replica that shares the database."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hashlib
from typing import ClassVar
from weakref import WeakKeyDictionary

from tortoise import connections

from .constants import (
    ADVISORY_KEY_BYTES,
    ADVISORY_LOCK_SQL,
    ADVISORY_UNLOCK_SQL,
    DATABASE_CONNECTION,
    POSTGRES_DIALECT,
)


class DatabaseLock:
    """One holder per key at a time, in this process and in every other one.

    Within the process an asyncio lock orders the callers, as before. On Postgres a session
    advisory lock, taken on a connection kept for as long as it is held, orders the replicas
    too; a replica that dies lets go with its connection. SQLite is one replica, so there the
    process lock is the whole of it. Nothing runs inside a transaction of the lock's own: what
    is written under it is committed as it goes, so a row written before an outside service
    is asked is there even if the answer never comes.

    Every lock of the same name shares its process locks, kept per event loop, so callers
    that each build their own still queue behind one another.
    """

    local: ClassVar[WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]]] = WeakKeyDictionary()

    def __init__(self, name: str) -> None:
        self.name = name

    def in_process(self, key: str) -> asyncio.Lock:
        held = self.local.setdefault(asyncio.get_running_loop(), {})
        return held.setdefault(f"{self.name}:{key}", asyncio.Lock())

    def number(self, key: str) -> int:
        digest = hashlib.blake2b(f"{self.name}:{key}".encode(), digest_size=ADVISORY_KEY_BYTES).digest()
        return int.from_bytes(digest, "big", signed=True)

    @asynccontextmanager
    async def held(self, key: str = "") -> AsyncIterator[None]:
        async with self.in_process(key):
            connection = connections.get(DATABASE_CONNECTION)
            if connection.capabilities.dialect != POSTGRES_DIALECT:
                yield
                return
            async with connection.acquire_connection() as session:
                await session.execute(ADVISORY_LOCK_SQL, self.number(key))
                try:
                    yield
                finally:
                    await session.execute(ADVISORY_UNLOCK_SQL, self.number(key))
