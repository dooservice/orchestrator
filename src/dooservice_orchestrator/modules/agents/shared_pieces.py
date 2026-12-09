"""Replaces a server's shared containers now instead of in the maintenance window.

It cuts service while each is replaced; Odoo images are not touched. Only one may be
unfinished at a time.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.jobs.api import JobDispatcherDep, JobRepository
from dooservice_protocol import AgentCapability
from dooservice_protocol.jobs import JobKind

from .dependencies import AgentDirectoryDep
from .errors import SharedApplyBusyError, SharedApplyUnavailableError
from .schemas import SharedApplyResponse


class SharedPiecesController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["agents"])
        self.router.add_api_route(
            "/agents/{agent_pk}/platform/apply-shared",
            self.apply_now,
            methods=["POST"],
            response_model=SharedApplyResponse,
        )

    async def apply_now(
        self, agent_pk: uuid.UUID, user_id: CurrentUserId, directory: AgentDirectoryDep, dispatcher: JobDispatcherDep
    ) -> SharedApplyResponse:
        agent = await directory.authorize_settings(agent_pk, user_id)
        if not agent.can(AgentCapability.APPLY_SHARED):
            raise SharedApplyUnavailableError()
        kind = str(JobKind.PLATFORM_APPLY_SHARED)
        if any(job.kind == kind for job in await JobRepository().unfinished_on(agent.id)):
            raise SharedApplyBusyError()
        return SharedApplyResponse(job_id=await dispatcher.dispatch(agent.id, agent.agent_id, kind, {}, user_id))
