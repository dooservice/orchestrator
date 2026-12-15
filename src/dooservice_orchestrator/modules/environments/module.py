from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.events import Events, Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.api import AgentReleases
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository
from dooservice_orchestrator.modules.jobs.ports import EnvironmentProjects, JobOutcomePort
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled
from dooservice_orchestrator.modules.resources.ports import WorkerPort

from .backups_router import BackupsController
from .deployments_router import DeploymentsController
from .domains_router import DomainsController
from .gone import GoneEnvironments
from .image_router import EnvironmentImageController
from .outcomes import EnvironmentOutcomes
from .overview_router import ProjectOverviewController
from .project_summaries import ProjectSummaries
from .router import EnvironmentsController
from .snapshots import EnvironmentSnapshots
from .summaries_router import ProjectSummariesController
from .temporary import TemporaryCopies
from .temporary_sweeper import TemporaryCopiesSweeper
from .workers import WorkerDispatcher


class EnvironmentsModule(Module):
    """Environment state lives on the agent; this module keeps the last known state of each one, to show
    while its server is away, and when each temporary copy expires."""

    name = "environments"
    provides = (WorkerPort, JobOutcomePort, ProjectSummaries, EnvironmentProjects)
    requires = (AgentReleases,)
    orm_model_modules = (
        "dooservice_orchestrator.modules.environments.temporary",
        "dooservice_orchestrator.modules.environments.snapshots",
    )

    def subscriptions(self) -> Mapping[type, Handler]:
        return {ProjectDeleted: self.project_deleted, ProjectsReconciled: self.projects_reconciled}

    async def project_deleted(self, event: ProjectDeleted) -> None:
        await TemporaryCopies().forget_project(event.project_id)
        await EnvironmentSnapshots().forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await TemporaryCopies().forget_projects_except(event.existing)
        await EnvironmentSnapshots().forget_projects_except(event.existing)
        if self.events is not None:
            await GoneEnvironments(self.events).announce()

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        self.events = ports.get(Events)
        dispatcher = JobDispatcher(
            ports.get(JobTransport), JobRepository(), ports.get(AgentReleases), ports.get(Events)
        )
        ports.provide(WorkerPort, WorkerDispatcher(ports.get(JobTransport), dispatcher, ProjectRepository()))
        ports.provide(JobOutcomePort, EnvironmentOutcomes(ports, ports.get(Events)))
        ports.provide(ProjectSummaries, ProjectSummaries(ports.get(JobTransport), ports))
        ports.provide(EnvironmentProjects, EnvironmentSnapshots())

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (TemporaryCopiesSweeper(app),)

    def __init__(self) -> None:
        self.events: Events | None = None
        self.routers = (
            EnvironmentsController().router,
            ProjectOverviewController().router,
            DomainsController().router,
            BackupsController().router,
            DeploymentsController().router,
            EnvironmentImageController().router,
            ProjectSummariesController().router,
        )
