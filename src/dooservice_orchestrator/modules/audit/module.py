from __future__ import annotations

from collections.abc import Sequence

from fastapi import FastAPI
from spica.background.periodic import Periodic
from spica.modules.ports import Ports
from spica.modules.registry import Listener, Module

from dooservice_orchestrator.modules.identity.api import UserRepository

from .constants import ANCHOR_EVERY_SECONDS, ANCHOR_FIRST_AFTER_SECONDS
from .ports import AuditAnchorStore, AuditTrail
from .repository import AuditAnchorRepository, AuditRepository
from .router import AuditController
from .service import AuditAnchoring, ChainedAuditTrail


class AuditModule(Module):
    """The append-only trail of sensitive actions, chained by hash and anchored every hour.

    Routes find the trail at request time, so it may boot after the storage module that
    keeps the anchors' copies.
    """

    name = "audit"
    provides = (AuditTrail,)
    requires = (AuditAnchorStore,)
    orm_model_modules = ("dooservice_orchestrator.modules.audit.models",)

    def __init__(self) -> None:
        self.routers = (AuditController().router,)

    async def on_startup(self, app: FastAPI) -> None:
        Ports.of(app).provide(AuditTrail, ChainedAuditTrail(AuditRepository(), UserRepository()))

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        anchoring = AuditAnchoring(AuditRepository(), AuditAnchorRepository(), Ports.of(app).get(AuditAnchorStore))
        return (
            Periodic(
                "audit anchoring",
                anchoring.anchor,
                every=ANCHOR_EVERY_SECONDS,
                first_after=ANCHOR_FIRST_AFTER_SECONDS,
            ),
        )
