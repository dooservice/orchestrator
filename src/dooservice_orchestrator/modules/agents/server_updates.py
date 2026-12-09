"""Update hours are stored here and pushed to the agent at once; a server that misses
them gets them from the first heartbeat showing it does not have them."""

from __future__ import annotations

import logging
import uuid

from dooservice_transport.protocol.update_schedule import UpdateSchedule, UpdateWindow
from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .dependencies import AgentDirectoryDep, AgentReleasesDep, AgentRepositoryDep, AgentSettingsDeliveryDep
from .errors import InvalidWindowError
from .releases.platform_schemas import UpdateScheduleSchema, UpdateWindowSchema
from .schemas import AgentResponse, RolloutResponse

log = logging.getLogger(__name__)


class ServerUpdatesController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["agents"])
        self.router.add_api_route(
            "/agents/{agent_pk}/update-schedule",
            self.set_update_schedule,
            methods=["PUT"],
            response_model=AgentResponse,
        )
        self.router.add_api_route("/agents/rollout", self.rollout, methods=["GET"], response_model=RolloutResponse)

    async def rollout(self, user_id: CurrentUserId, releases: AgentReleasesDep) -> RolloutResponse:
        """The same for everybody signed in: it names no server."""
        return RolloutResponse.of(releases.current)

    async def set_update_schedule(
        self,
        agent_pk: uuid.UUID,
        data: UpdateScheduleSchema,
        user_id: CurrentUserId,
        agents: AgentRepositoryDep,
        directory: AgentDirectoryDep,
        releases: AgentReleasesDep,
        settings: AgentSettingsDeliveryDep,
    ) -> AgentResponse:
        await directory.authorize_settings(agent_pk, user_id)
        agent = await agents.set_update_schedule(agent_pk, self.schedule_of(data))
        try:
            await settings.deliver(agent)
        except Exception:
            log.warning("could not give %s its update hours now; its heartbeat will", agent.agent_id)
        return AgentResponse.of(agent, releases)

    @classmethod
    def schedule_of(cls, data: UpdateScheduleSchema) -> UpdateSchedule:
        return UpdateSchedule(
            timezone=data.timezone,
            automatic=data.automatic,
            maintenance_window=cls.window_of(data.maintenance_window),
        )

    @staticmethod
    def window_of(window: UpdateWindowSchema) -> UpdateWindow:
        if window.start_hour == window.end_hour:
            raise InvalidWindowError(window.start_hour)
        return UpdateWindow(window.start_hour, window.end_hour)
