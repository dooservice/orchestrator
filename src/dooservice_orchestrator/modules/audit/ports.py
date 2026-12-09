from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Protocol

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.storage.domain import Destination

from .domain import Actor, AnchorProblem, AuditAnchor, AuditScope, AuditValue, Subject


class AuditTrail(Protocol):
    """Writes a sensitive action down in the chained trail.

    Called once the action went through. `data` stays small, holds no secret and no
    person's details: the actor's email is the only personal data an entry keeps.
    """

    async def record(
        self,
        actor: Actor,
        action: StrEnum,
        subject: Subject,
        scope: AuditScope | None = None,
        data: Mapping[str, AuditValue] | None = None,
    ) -> None: ...


class AuditAnchorStore(Protocol):
    """Where the hourly anchors are copied off this server: the platform's buckets, which
    the storage module holds the credentials of. Empty when none is configured."""

    destinations: list[Destination]

    @property
    def enabled(self) -> bool: ...

    async def put(self, anchor: AuditAnchor) -> list[str]: ...

    async def copies_in(self, destination: Destination) -> tuple[list[AuditAnchor], list[AnchorProblem]]: ...


class AuditTrailRequest:
    """How a route asks for the trail. Kept beside the port so recording an action never
    imports the audit module's behaviour."""

    @staticmethod
    def provide(request: Request) -> AuditTrail:
        return Ports.of(request.app).get(AuditTrail)


AuditTrailDep = Annotated[AuditTrail, Depends(AuditTrailRequest.provide)]
