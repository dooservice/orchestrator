from __future__ import annotations

from dooservice_orchestrator.modules.agents.events import AgentChanged
from dooservice_orchestrator.modules.alerts.events import AlertChanged
from dooservice_orchestrator.modules.environments.events import EnvironmentChanged, EnvironmentRemoved
from dooservice_orchestrator.modules.jobs.events import JobChanged
from dooservice_orchestrator.modules.orgs.events import MembersChanged

from .audience import NoticeAudience
from .domain import NoticeKind
from .notices import LiveNotices


class NoticeForwarder:
    """Turns the platform's events into notices, each only on the subjects of the organizations it concerns."""

    def __init__(self, notices: LiveNotices, audience: NoticeAudience) -> None:
        self.notices = notices
        self.audience = audience

    async def job_changed(self, event: JobChanged) -> None:
        body: dict[str, object] = {
            "id": str(event.job_id),
            "status": event.status,
            "agent_pk": str(event.agent_pk),
            "environment_id": event.environment_id,
        }
        for org_id in await self.audience.of_job(event.agent_pk, event.environment_id):
            await self.notices.send(org_id, NoticeKind.JOB_UPDATED, body)

    async def agent_changed(self, event: AgentChanged) -> None:
        if event.org_id is not None:
            body: dict[str, object] = {"pk": str(event.agent_pk), "online": event.online, "version": event.version}
            await self.notices.send(event.org_id, NoticeKind.AGENT_UPDATED, body)

    async def environment_changed(self, event: EnvironmentChanged | EnvironmentRemoved) -> None:
        org_id = await self.audience.owner_of_project(event.project_id)
        if org_id is not None:
            body: dict[str, object] = {"project": str(event.project_id), "env": event.environment_id}
            await self.notices.send(org_id, NoticeKind.ENVIRONMENT_UPDATED, body)

    async def alert_changed(self, event: AlertChanged) -> None:
        if event.org_id is None:
            return
        body: dict[str, object] = {
            "id": event.alert_id,
            "kind": event.kind,
            "agent_pk": str(event.agent_pk),
            "project": str(event.project_id) if event.project_id else None,
        }
        kind = NoticeKind.ALERT_CREATED if event.opened else NoticeKind.ALERT_RESOLVED
        await self.notices.send(event.org_id, kind, body)

    async def members_changed(self, event: MembersChanged) -> None:
        await self.notices.send(event.org_id, NoticeKind.MEMBERS_UPDATED, {})
