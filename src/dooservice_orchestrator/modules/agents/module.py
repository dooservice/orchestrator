from __future__ import annotations

from collections.abc import Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.database.pruning import TablePruning
from dooservice_orchestrator.modules.agents.ports import UsagePort
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.jobs.ports import AgentVersionGate, CreationRoom, JobAgents, RenewedImagePort
from dooservice_orchestrator.modules.nats_identity.ports import AgentRecords

from .config import AgentsConfig
from .enrolment.enrollments import StaleEnrollmentSweeper
from .fleet.heartbeat import HeartbeatListener
from .history import MetricsHistory
from .odoo_versions_router import OdooVersionsController
from .releases.releases import AgentReleases, ReleaseWatcher
from .releases.renewed_image import RenewedImage
from .repository import AgentRepository
from .rollout import RolloutController
from .router import AgentEnrollmentController, AgentsController, EnrollmentTokensController
from .server_updates import ServerUpdatesController
from .shared_pieces import SharedPiecesController


class AgentsModule(Module):
    name = "agents"
    provides = (AgentReleases, AgentRecords, AgentVersionGate, JobAgents, RenewedImagePort)
    requires = (PlatformDomainsPort,)
    config_sections = (AgentsConfig,)
    orm_model_modules = ("dooservice_orchestrator.modules.agents.models",)

    def __init__(self) -> None:
        self.routers = (
            AgentEnrollmentController().router,
            AgentsController().router,
            EnrollmentTokensController().router,
            OdooVersionsController().router,
            RolloutController().router,
            ServerUpdatesController().router,
            SharedPiecesController().router,
        )

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        ports.provide(AgentReleases, AgentReleases(config.section(AgentsConfig)))
        ports.provide(AgentRecords, AgentRepository())
        ports.provide(AgentVersionGate, ports.get(AgentReleases))
        ports.provide(JobAgents, AgentRepository())
        ports.provide(RenewedImagePort, RenewedImage())

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        ports = Ports.of(app)
        return (
            HeartbeatListener(
                ports.get(JobTransport),
                AgentRepository(),
                ports.get(UsagePort),
                ports.get(PlatformDomainsPort),
                ports.get(Events),
                room=ports.get(CreationRoom),
            ),
            ReleaseWatcher(ports.get(AgentReleases)),
            StaleEnrollmentSweeper(ports.get(PlatformDomainsPort)),
            TablePruning("server metrics", MetricsHistory.prune),
        )
