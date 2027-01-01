from __future__ import annotations

from fastapi import FastAPI
from spica.config.config import Config
from spica.modules.ports import Ports
from spica.modules.registry import Module

from dooservice_orchestrator.modules.notifications.mailer import Mailer

from .config import BrandConfig, EmailConfig
from .mailer import MailerFactory
from .templates import EmailTemplates


class NotificationsModule(Module):
    name = "notifications"
    provides = (
        Mailer,
        EmailTemplates,
    )
    config_sections = (BrandConfig, EmailConfig)

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        ports.provide(
            Mailer, MailerFactory.create_mailer(config.section(EmailConfig), config.section(BrandConfig).product_name)
        )
        ports.provide(EmailTemplates, EmailTemplates(config.section(BrandConfig)))
