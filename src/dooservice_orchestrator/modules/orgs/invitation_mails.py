from __future__ import annotations

from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer

from .constants import INVITATION_PATH
from .domain import Invitation


class InvitationMails:
    """The invitation email, in the invitee's language when their account says one."""

    def __init__(self, mailer: Mailer, templates: EmailTemplates, panel_url: str, product_name: str) -> None:
        self.mailer = mailer
        self.templates = templates
        self.panel_url = panel_url.rstrip("/")
        self.product_name = product_name

    def compose(self, invitation: Invitation, token: str, org: str, inviter: str, language: str) -> tuple[str, str]:
        role = self.templates.text(language, f"members.invitation.roles.{invitation.role}")
        values = {"org": org, "inviter": inviter, "product": self.product_name, "role": role}

        def text(key: str) -> str:
            return self.templates.text(language, f"members.invitation.{key}", **values)

        headline = text("subject")
        html = self.templates.render(
            "notice.html",
            language,
            label=self.templates.text(language, "tags.account"),
            headline=headline,
            detail=text("detail"),
            action=text("action"),
            action_url=self.panel_url + INVITATION_PATH.format(token=token),
            note=text("note"),
        )
        return self.templates.tagged(language, "account", headline), html

    async def send(self, invitation: Invitation, token: str, org: str, inviter: str, language: str) -> None:
        subject, html = self.compose(invitation, token, org, inviter, language)
        await self.mailer.send(invitation.email, subject, html)
