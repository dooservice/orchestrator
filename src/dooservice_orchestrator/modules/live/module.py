from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.events import AgentChanged
from dooservice_orchestrator.modules.alerts.events import AlertChanged
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.events import EnvironmentChanged, EnvironmentRemoved
from dooservice_orchestrator.modules.jobs.events import JobChanged
from dooservice_orchestrator.modules.orgs.events import MembersChanged

from .audience import NoticeAudience
from .forwarding import NoticeForwarder
from .notices import LiveNotices
from .router import LiveController


class LiveModule(Module):
    """Publishes notices on `ui.<org_id>.<kind>` and hands each signed-in person a credential to hear their own."""

    name = "live"

    def __init__(self) -> None:
        self.routers = (LiveController().router,)
        self.forwarder: NoticeForwarder | None = None

    async def on_startup(self, app: FastAPI) -> None:
        self.forwarder = NoticeForwarder(LiveNotices(Ports.of(app).get(JobTransport)), NoticeAudience())

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            JobChanged: self.job_changed,
            AgentChanged: self.agent_changed,
            EnvironmentChanged: self.environment_changed,
            EnvironmentRemoved: self.environment_changed,
            AlertChanged: self.alert_changed,
            MembersChanged: self.members_changed,
        }

    async def job_changed(self, event: JobChanged) -> None:
        if self.forwarder is not None:
            await self.forwarder.job_changed(event)

    async def agent_changed(self, event: AgentChanged) -> None:
        if self.forwarder is not None:
            await self.forwarder.agent_changed(event)

    async def environment_changed(self, event: EnvironmentChanged | EnvironmentRemoved) -> None:
        if self.forwarder is not None:
            await self.forwarder.environment_changed(event)

    async def alert_changed(self, event: AlertChanged) -> None:
        if self.forwarder is not None:
            await self.forwarder.alert_changed(event)

    async def members_changed(self, event: MembersChanged) -> None:
        if self.forwarder is not None:
            await self.forwarder.members_changed(event)
