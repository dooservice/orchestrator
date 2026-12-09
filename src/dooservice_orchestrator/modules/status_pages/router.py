from __future__ import annotations

from datetime import UTC, datetime
import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.agents.api import AgentDirectoryDep, AgentRepositoryDep
from dooservice_orchestrator.modules.agents.errors import AgentNotFoundError
from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .constants import HISTORY
from .errors import StatusPageNotFoundError
from .outages import Outages
from .report import Report
from .repository import StatusPages
from .schemas import StatusPageRequest, StatusPageResponse, StatusReport


class StatusPagesController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["status pages"])
        self.pages = StatusPages()
        add = self.router.add_api_route
        add("/public/status/{slug}", self.public, methods=["GET"], response_model=StatusReport)
        path = "/agents/{agent_pk}/status-page"
        add(path, self.read, methods=["GET"], response_model=StatusPageResponse)
        add(path, self.turn_on, methods=["PUT"], response_model=StatusPageResponse)
        add(path, self.turn_off, methods=["DELETE"], status_code=204)
        add(f"{path}/rotate", self.rotate, methods=["POST"], response_model=StatusPageResponse)

    async def public(self, slug: str, agents: AgentRepositoryDep) -> StatusReport:
        page = await self.pages.by_slug(slug)
        if page is None:
            raise StatusPageNotFoundError()
        try:
            agent = await agents.get(page.agent_pk)
        except AgentNotFoundError as missing:
            raise StatusPageNotFoundError() from missing
        outages = await Outages().of(agent.id, datetime.now(UTC) - HISTORY)
        return Report(agent, outages).build(page.title)

    async def read(
        self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep
    ) -> StatusPageResponse:
        await directory.authorize_settings(agent_pk, user_id)
        page = await self.pages.of_agent(agent_pk)
        if page is None:
            return StatusPageResponse(enabled=False)
        return StatusPageResponse(enabled=True, slug=page.slug, title=page.title)

    async def turn_on(
        self, agent_pk: uuid.UUID, data: StatusPageRequest, user_id: CurrentUserId, directory: AgentDirectoryDep
    ) -> StatusPageResponse:
        await directory.authorize_settings(agent_pk, user_id)
        page = await self.pages.turn_on(agent_pk, data.title)
        return StatusPageResponse(enabled=True, slug=page.slug, title=page.title)

    async def rotate(
        self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep
    ) -> StatusPageResponse:
        await directory.authorize_settings(agent_pk, user_id)
        page = await self.pages.of_agent(agent_pk)
        if page is None:
            raise StatusPageNotFoundError()
        page = await self.pages.rotate(page)
        return StatusPageResponse(enabled=True, slug=page.slug, title=page.title)

    async def turn_off(self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep) -> None:
        await directory.authorize_settings(agent_pk, user_id)
        await self.pages.turn_off(agent_pk)
