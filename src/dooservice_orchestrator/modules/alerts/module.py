from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.events import Events, Handler
from dooservice_kernel.periodic import Periodic
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.database.pruning import TablePruning
from dooservice_orchestrator.modules.agents.api import AgentReleases, AgentRepository
from dooservice_orchestrator.modules.agents.events import AgentDeleted
from dooservice_orchestrator.modules.alerts.ports import AlertRecipientPort
from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved, EnvironmentsGone
from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer
from dooservice_orchestrator.modules.orgs.events import OrgDeleted
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled
from dooservice_orchestrator.modules.storage.api import BackupHealth

from .constants import WEEKLY_REPORT_CHECK_SECONDS
from .forgetting import AlertForgetting
from .repository import AlertRepository
from .router import AlertsController
from .service import AlertService
from .sweeper import AlertSweeper
from .weekly import WeeklyMail


class AlertsModule(Module):
    name = "alerts"
    requires = (
        Mailer,
        EmailTemplates,
        AgentReleases,
        AlertRecipientPort,
    )
    orm_model_modules = ("dooservice_orchestrator.modules.alerts.models",)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            ProjectDeleted: self.project_deleted,
            ProjectsReconciled: self.projects_reconciled,
            OrgDeleted: self.org_deleted,
            AgentDeleted: self.agent_deleted,
            EnvironmentRemoved: self.environment_removed,
            EnvironmentsGone: self.environments_gone,
        }

    async def project_deleted(self, event: ProjectDeleted) -> None:
        await AlertRepository().forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await AlertRepository().forget_projects_except(event.existing)

    async def org_deleted(self, event: OrgDeleted) -> None:
        await AlertForgetting().organization(event.org_id)

    async def agent_deleted(self, event: AgentDeleted) -> None:
        await AlertForgetting().server(event.agent_pk)

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await AlertForgetting().environments(frozenset({event.environment_id}))

    async def environments_gone(self, event: EnvironmentsGone) -> None:
        await AlertForgetting().environments(event.environment_ids)

    def __init__(self) -> None:
        self.routers = (AlertsController().router,)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        ports = Ports.of(app)
        service = AlertService(
            AgentRepository(),
            AlertRepository(),
            ports.get(AlertRecipientPort),
            ports.get(Mailer),
            ports.get(EmailTemplates),
            ports.get(AgentReleases),
            backups=ports.get(BackupHealth) if ports.has(BackupHealth) else None,
            panel_url=ports.get(Config).server.frontend_url,
            events=ports.get(Events),
        )
        weekly = WeeklyMail(
            ports.get(AlertRecipientPort),
            ports.get(Mailer),
            ports.get(EmailTemplates),
            ports.get(Config).server.frontend_url,
        )
        return (
            AlertSweeper(service),
            TablePruning("resolved alerts", AlertRepository().prune),
            Periodic("weekly report", weekly.run, every=WEEKLY_REPORT_CHECK_SECONDS, first_after=300),
        )
