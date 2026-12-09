from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.agents.api import AgentDirectoryDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_protocol import AgentCapability, CollectorTrigger

from .dependencies import CollectorServiceDep
from .errors import CollectorOfflineError, CollectorUnavailableError
from .repository import CollectorRuns
from .schemas import CollectorRunResponse, CollectorRunSchema, CollectorRunsResponse


class CollectorController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["agents"])
        self.router.add_api_route(
            "/agents/{agent_pk}/collector/runs", self.runs, methods=["GET"], response_model=CollectorRunsResponse
        )
        self.router.add_api_route(
            "/agents/{agent_pk}/collector/run", self.run_now, methods=["POST"], response_model=CollectorRunResponse
        )

    async def runs(
        self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep
    ) -> CollectorRunsResponse:
        agent = await directory.authorize_settings(agent_pk, user_id)
        runs = await CollectorRuns.recent(agent.id)
        return CollectorRunsResponse(
            runs=[CollectorRunSchema.of(run) for run in runs], freed_bytes=sum(run.freed_bytes for run in runs)
        )

    async def run_now(
        self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep, collector: CollectorServiceDep
    ) -> CollectorRunResponse:
        """Removes every leftover, whatever was due."""
        agent = await directory.authorize_settings(agent_pk, user_id)
        if not agent.can(AgentCapability.COLLECTOR):
            raise CollectorUnavailableError()
        if not agent.online:
            raise CollectorOfflineError()
        run = await collector.run(agent, CollectorTrigger.MANUAL)
        return CollectorRunResponse(run=CollectorRunSchema.of(run) if run else None)
