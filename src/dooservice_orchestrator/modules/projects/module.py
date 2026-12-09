from __future__ import annotations

from collections.abc import Sequence
import logging

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.access.ports import OrgStandingPort
from dooservice_orchestrator.modules.agents.ports import AgentAccessPort
from dooservice_orchestrator.modules.orgs.ports import OrgResourcesPort

from .adapters import AgentAccessAdapter, OrgResourcesAdapter, OrgStandingAdapter
from .ports import NoProjectHold, NoProjectQuota, ProjectHoldPort, ProjectQuotaPort
from .reconciler import ProjectsReconciler
from .router import ProjectsController

log = logging.getLogger(__name__)


class ProjectsModule(Module):
    name = "projects"
    provides = (
        AgentAccessPort,
        OrgResourcesPort,
        OrgStandingPort,
        ProjectQuotaPort,
        ProjectHoldPort,
    )
    orm_model_modules = ("dooservice_orchestrator.modules.projects.models",)

    def __init__(self) -> None:
        self.routers = (ProjectsController().router,)

    async def on_startup(self, app: FastAPI) -> None:
        """No limit on projects and no hold on them unless another module sets one."""
        ports = Ports.of(app)
        ports.provide(ProjectQuotaPort, NoProjectQuota(), default=True)
        ports.provide(ProjectHoldPort, NoProjectHold(), default=True)
        ports.provide(AgentAccessPort, AgentAccessAdapter())
        ports.provide(OrgResourcesPort, OrgResourcesAdapter())
        ports.provide(OrgStandingPort, OrgStandingAdapter())

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (ProjectsReconciler(Ports.of(app).get(Events)),)
