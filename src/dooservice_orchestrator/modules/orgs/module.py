from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.events import Events, Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.identity.ports import MembershipPort
from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer
from dooservice_orchestrator.modules.projects.events import ProjectDeleted, ProjectsReconciled

from .events import OrgDeleted
from .invitation_repository import InvitationRepository
from .invitation_router import InvitationLinksController, OrgInvitationsController
from .membership import MembershipAdapter
from .ports import NothingToClose, OrgClosingPort
from .repository import OrgMemberProjectRepository
from .router import OrgMembersController, OrgsController


class OrgsModule(Module):
    name = "orgs"
    provides = (MembershipPort, OrgClosingPort)
    requires = (
        Mailer,
        EmailTemplates,
    )
    orm_model_modules = (
        "dooservice_orchestrator.modules.orgs.models",
        "dooservice_orchestrator.modules.orgs.invitation_models",
    )

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            ProjectDeleted: self.project_deleted,
            ProjectsReconciled: self.projects_reconciled,
            OrgDeleted: self.org_deleted,
        }

    async def org_deleted(self, event: OrgDeleted) -> None:
        await InvitationRepository().forget_org(event.org_id)

    async def project_deleted(self, event: ProjectDeleted) -> None:
        await OrgMemberProjectRepository().forget_project(event.project_id)

    async def projects_reconciled(self, event: ProjectsReconciled) -> None:
        await OrgMemberProjectRepository().forget_projects_except(event.existing)

    def __init__(self) -> None:
        self.routers = (
            OrgsController().router,
            OrgMembersController().router,
            OrgInvitationsController().router,
            InvitationLinksController().router,
        )

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        ports.provide(OrgClosingPort, NothingToClose(), default=True)
        ports.provide(MembershipPort, MembershipAdapter(ports, ports.get(Events)))
