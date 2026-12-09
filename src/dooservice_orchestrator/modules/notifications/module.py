from __future__ import annotations

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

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
