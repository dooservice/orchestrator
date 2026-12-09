from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.alerts.ports import AlertRecipientPort
from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer
from dooservice_orchestrator.modules.orgs.api import OrganizationRepository
from dooservice_orchestrator.modules.orgs.events import OrgDeleted

from .links_router import AudienceLinksController
from .models import AlertMemberLevelModel, AlertRecipientModel
from .recipients import OrgAudience
from .router import AudienceController


class AudienceModule(Module):
    """Who hears an organization's alerts; the alerts module asks it through AlertRecipientPort."""

    name = "audience"
    provides = (AlertRecipientPort,)
    requires = (Mailer, EmailTemplates)
    orm_model_modules = ("dooservice_orchestrator.modules.audience.models",)

    def __init__(self) -> None:
        self.routers = (AudienceLinksController().router, AudienceController().router)

    async def on_startup(self, app: FastAPI) -> None:
        Ports.of(app).provide(AlertRecipientPort, OrgAudience(OrganizationRepository()))

    def subscriptions(self) -> Mapping[type, Handler]:
        return {OrgDeleted: self.org_deleted}

    async def org_deleted(self, event: OrgDeleted) -> None:
        await AlertRecipientModel.filter(org_id=event.org_id).delete()
        await AlertMemberLevelModel.filter(org_id=event.org_id).delete()
