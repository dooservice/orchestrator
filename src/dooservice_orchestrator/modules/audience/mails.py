from __future__ import annotations

from dooservice_orchestrator.modules.notifications.api import EmailTemplates


class AudienceMails:
    def __init__(self, templates: EmailTemplates, panel_url: str) -> None:
        self.templates = templates
        self.panel_url = panel_url.rstrip("/")

    def invitation(self, org: str, token: str, language: str) -> tuple[str, str]:
        return self.notice("invitation", org, language, f"{self.panel_url}/alerts/confirm?token={token}", tag="account")

    def test(self, org: str, language: str) -> tuple[str, str]:
        return self.notice("test", org, language, f"{self.panel_url}/organization/alerts", tag="test")

    def notice(self, name: str, org: str, language: str, url: str, *, tag: str) -> tuple[str, str]:
        def text(key: str) -> str:
            return self.templates.text(language, f"audience.{name}.{key}", org=org)

        headline = text("headline")
        html = self.templates.render(
            "notice.html",
            language,
            label=self.templates.text(language, f"tags.{tag}"),
            headline=headline,
            detail=text("detail"),
            action=text("action"),
            action_url=url,
            note=text("note"),
        )
        return self.templates.tagged(language, tag, headline), html
