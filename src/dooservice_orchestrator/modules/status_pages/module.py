from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.events import Handler
from dooservice_kernel.registry import Module

from dooservice_orchestrator.modules.agents.events import AgentDeleted

from .repository import StatusPages
from .router import StatusPagesController


class StatusPagesModule(Module):
    name = "status_pages"
    orm_model_modules = ("dooservice_orchestrator.modules.status_pages.models",)

    def __init__(self) -> None:
        self.routers = (StatusPagesController().router,)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {AgentDeleted: self.agent_deleted}

    async def agent_deleted(self, event: AgentDeleted) -> None:
        await StatusPages().turn_off(event.agent_pk)
