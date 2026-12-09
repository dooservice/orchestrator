from __future__ import annotations

from datetime import datetime

import msgspec

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.projects.api import ProjectRepository

from .domain import AlertKind, AlertScope
from .models import AlertModel


class AlertMail(msgspec.Struct):
    kind: AlertKind
    resolved: bool
    server: str
    subject: str
    since: datetime
    zone: str
    link: str
    detail: str = ""
    project: str = ""
    environment: str = ""
    ended: datetime | None = None


class AlertMails:
    def __init__(self, panel_url: str) -> None:
        self.panel_url = panel_url.rstrip("/")

    async def of(self, agent: Agent, event: AlertModel, opened: AlertModel | None = None) -> AlertMail:
        """`opened` is the event a resolution closes."""
        server = agent.name or agent.agent_id
        mail = AlertMail(
            kind=AlertKind(event.kind),
            resolved=opened is not None,
            server=server,
            subject=server,
            since=(opened or event).occurred_at,
            ended=event.occurred_at if opened is not None else None,
            zone=agent.update_schedule.timezone or agent.platform.system_timezone or "UTC",
            detail=(opened or event).detail,
            link=f"{self.panel_url}/servers/{agent.id}",
        )
        if event.scope == AlertScope.ENVIRONMENT and event.project_id is not None:
            project = await ProjectRepository().find(event.project_id)
            mail.project = project.project_name if project else ""
            mail.environment = event.subject
            mail.subject = f"{mail.project}/{event.subject}" if mail.project else event.subject
            mail.link = f"{self.panel_url}/projects/{event.project_id}?env={event.environment_id}"
        return mail

    def leave_link(self, token: str) -> str:
        """Only for added addresses; operators leave from the panel instead."""
        return f"{self.panel_url}/alerts/leave?token={token}" if token else ""
