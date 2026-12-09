from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.events import AgentDeleted
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort

from .orphans import OrphanNames
from .repository import CollectorRuns
from .rounds import CollectorRounds
from .router import CollectorController
from .service import CollectorService


class CollectorModule(Module):
    name = "collector"
    provides = (CollectorService,)
    requires = (PlatformDomainsPort,)
    orm_model_modules = ("dooservice_orchestrator.modules.collector.models",)

    def __init__(self) -> None:
        self.routers = (CollectorController().router,)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {AgentDeleted: self.agent_deleted}

    async def agent_deleted(self, event: AgentDeleted) -> None:
        await CollectorRuns.forget(event.agent_pk)

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        orphans = OrphanNames(ports.get(PlatformDomainsPort))
        ports.provide(CollectorService, CollectorService(ports.get(JobTransport), orphans))

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (CollectorRounds(Ports.of(app).get(CollectorService), AgentRepository()),)
