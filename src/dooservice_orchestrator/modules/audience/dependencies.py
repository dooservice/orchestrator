from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from spica.config.config import Config
from spica.modules.ports import Ports

from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer
from dooservice_orchestrator.modules.orgs.api import OrganizationRepository

from .mails import AudienceMails
from .service import AlertAudienceService


class AudienceDependencies:
    @staticmethod
    def provide_audience(request: Request) -> AlertAudienceService:
        ports = Ports.of(request.app)
        mails = AudienceMails(ports.get(EmailTemplates), ports.get(Config).server.frontend_url)
        return AlertAudienceService(OrganizationRepository(), ports.get(Mailer), mails)


AudienceDep = Annotated[AlertAudienceService, Depends(AudienceDependencies.provide_audience)]
