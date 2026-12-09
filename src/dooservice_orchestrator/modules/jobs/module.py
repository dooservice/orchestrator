from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.events import Events, Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.database.pruning import TablePruning
from dooservice_orchestrator.modules.agents.events import AgentDeleted
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.cluster.ports import Leadership
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved

from .history import JobHistoryController
from .ports import (
    AgentVersionGate,
    CreationRoom,
    EnvironmentProjects,
    JobAgents,
    JobOutcomePort,
    NoSubmoduleReports,
    RenewedImagePort,
    SubmoduleReportsPort,
)
from .removed_environment import RemovedEnvironment
from .removed_server import RemovedServer
from .repository import JobRepository
from .results import ResultsListener
from .router import JobsController


class JobsModule(Module):
    name = "jobs"
    provides = (SubmoduleReportsPort,)
    requires = (PlatformDomainsPort, AgentVersionGate, JobAgents, RenewedImagePort, CreationRoom, EnvironmentProjects)
    orm_model_modules = ("dooservice_orchestrator.modules.jobs.models",)

    def __init__(self) -> None:
        self.routers = (JobHistoryController().router, JobsController().router)
        self.app: FastAPI | None = None

    async def on_startup(self, app: FastAPI) -> None:
        self.app = app
        Ports.of(app).provide(SubmoduleReportsPort, NoSubmoduleReports(), default=True)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {AgentDeleted: self.agent_deleted, EnvironmentRemoved: self.environment_removed}

    async def agent_deleted(self, event: AgentDeleted) -> None:
        if self.app is not None:
            await RemovedServer(Ports.of(self.app).get(JobTransport), JobRepository()).clear(event)

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await RemovedEnvironment.clear(event)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        ports = Ports.of(app)
        return (
            ResultsListener(
                ports.get(JobTransport),
                JobRepository(),
                ports.get(JobAgents),
                domains=ports.get(PlatformDomainsPort),
                outcomes=ports.get(JobOutcomePort),
                reports=ports.get(SubmoduleReportsPort),
                images=ports.get(RenewedImagePort),
                room=ports.get(CreationRoom),
                events=ports.get(Events),
                shared=ports.has(Leadership) and ports.get(Leadership).shared(),
            ),
            TablePruning("finished jobs", JobRepository().prune),
        )
