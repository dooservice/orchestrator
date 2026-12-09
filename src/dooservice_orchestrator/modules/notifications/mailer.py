from __future__ import annotations

from typing import Protocol

from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType
from pydantic import NameEmail, SecretStr

from .config import EmailConfig
from .errors import EmailNotConfiguredError


class Mailer(Protocol):
    async def send(self, to: str, subject: str, html: str) -> None: ...


class SmtpMailer:
    def __init__(self, config: EmailConfig, sender_name: str) -> None:
        self.inner = FastMail(
            ConnectionConfig(
                MAIL_USERNAME=config.username,
                MAIL_PASSWORD=SecretStr(config.password),
                MAIL_FROM=config.from_address,
                MAIL_PORT=config.port,
                MAIL_SERVER=config.host,
                MAIL_FROM_NAME=sender_name,
                MAIL_STARTTLS=config.use_tls,
                MAIL_SSL_TLS=config.use_ssl,
                USE_CREDENTIALS=bool(config.username),
                VALIDATE_CERTS=True,
            )
        )

    async def send(self, to: str, subject: str, html: str) -> None:
        message = MessageSchema(
            subject=subject,
            recipients=[NameEmail(name="", email=to)],
            body=html,
            subtype=MessageType.html,
        )
        await self.inner.send_message(message)


class NullMailer:
    """Used when SMTP is not configured: every send fails with a 503 domain error."""

    async def send(self, to: str, subject: str, html: str) -> None:
        raise EmailNotConfiguredError()


class MailerFactory:
    @staticmethod
    def create_mailer(config: EmailConfig, sender_name: str) -> Mailer:
        match config.configured:
            case True:
                return SmtpMailer(config, sender_name)
            case _:
                return NullMailer()
