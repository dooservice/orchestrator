from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
import logging
import uuid

from spica.database.unit_of_work import UnitOfWork
from tortoise.exceptions import IntegrityError

from dooservice_orchestrator.database.locking import DatabaseLock
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.identity.errors import UserNotFoundError

from .chain import AuditLink
from .constants import APPEND_ATTEMPTS, CHAIN_LOCK
from .domain import (
    Actor,
    ActorKind,
    AuditAnchor,
    AuditEntry,
    AuditScope,
    AuditValue,
    StoredAnchor,
    Subject,
)
from .ports import AuditAnchorStore
from .repository import AuditAnchorRepository, AuditRepository

log = logging.getLogger(__name__)


class ChainedAuditTrail:
    """The trail's one writer at a time, across every replica.

    The lock keeps two writers from taking the same sequence: within a process, and on
    Postgres between replicas. The unique sequence refuses whoever got past it anyway, who
    then reads the new head and tries again: the chain never forks. A failure to record is
    logged and never undoes the action, which has already happened by the time it is recorded.
    """

    def __init__(self, trail: AuditRepository, users: UserRepository) -> None:
        self.trail = trail
        self.users = users
        self.lock = DatabaseLock(CHAIN_LOCK)

    async def record(
        self,
        actor: Actor,
        action: StrEnum,
        subject: Subject,
        scope: AuditScope | None = None,
        data: Mapping[str, AuditValue] | None = None,
    ) -> None:
        try:
            await self.append(actor, action, subject, scope or AuditScope(), dict(data or {}))
        except Exception:
            log.exception("could not record %s by %s %s in the audit trail", action, actor.kind, actor.id)

    async def append(
        self, actor: Actor, action: StrEnum, subject: Subject, scope: AuditScope, data: dict[str, AuditValue]
    ) -> AuditEntry:
        email = await self.email_of(actor)
        for _ in range(APPEND_ATTEMPTS - 1):
            try:
                return await self.append_once(actor, email, action, subject, scope, data)
            except IntegrityError:
                continue
        return await self.append_once(actor, email, action, subject, scope, data)

    async def append_once(
        self,
        actor: Actor,
        email: str,
        action: StrEnum,
        subject: Subject,
        scope: AuditScope,
        data: dict[str, AuditValue],
    ) -> AuditEntry:
        async with self.lock.held(), UnitOfWork.atomic():
            entry = AuditLink.after(
                await self.trail.last(),
                datetime.now(UTC).replace(microsecond=0),
                actor,
                email,
                action,
                scope,
                subject,
                data,
            )
            await self.trail.append(entry)
        return entry

    async def email_of(self, actor: Actor) -> str:
        if actor.kind is not ActorKind.USER:
            return ""
        try:
            return (await self.users.get(uuid.UUID(actor.id))).email
        except UserNotFoundError:
            return ""


class AuditAnchoring:
    """Every hour, the head of the chain is written down: here, and in the platform's
    buckets when there are any. Nothing is written while the chain has not grown."""

    def __init__(self, trail: AuditRepository, anchors: AuditAnchorRepository, remote: AuditAnchorStore) -> None:
        self.trail = trail
        self.anchors = anchors
        self.remote = remote

    async def anchor(self) -> StoredAnchor | None:
        head = await self.trail.last()
        previous = await self.anchors.last()
        if head is None or (previous is not None and previous.anchor.sequence >= head.sequence):
            return None
        anchor = AuditAnchor(sequence=head.sequence, head_hash=head.hash, anchored_at=datetime.now(UTC))
        copies = await self.remote.put(anchor) if self.remote.enabled else []
        if not copies:
            log.warning("audit anchor %d kept on this server only: no platform storage took it", anchor.sequence)
        stored = StoredAnchor(anchor=anchor, copies=copies)
        await self.anchors.add(stored)
        return stored
