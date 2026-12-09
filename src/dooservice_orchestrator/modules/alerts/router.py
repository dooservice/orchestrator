from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Query

from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole

from .constants import HISTORY_MAX_PAGE, HISTORY_PAGE
from .history import AlertHistory
from .repository import AlertRepository
from .schemas import AlertHistoryPage, AlertResponse


class AlertsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/alerts", tags=["alerts"])
        self.router.add_api_route("", self.list_alerts, methods=["GET"], response_model=list[AlertResponse])
        self.router.add_api_route("/history", self.history, methods=["GET"], response_model=AlertHistoryPage)

    async def list_alerts(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        org_id: uuid.UUID,
        agent_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
    ) -> list[AlertResponse]:
        """Any member may see open alerts, not only administrators: an outage stops everyone's work."""
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        alerts = await AlertRepository().open_for_orgs([access.org_id], agent_id, project_id)
        return await AlertResponse.many(alerts)

    async def history(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        org_id: uuid.UUID,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=HISTORY_MAX_PAGE)] = HISTORY_PAGE,
        agent_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
    ) -> AlertHistoryPage:
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        return await AlertHistory().page(access.org_id, before, limit, agent_id, project_id)
