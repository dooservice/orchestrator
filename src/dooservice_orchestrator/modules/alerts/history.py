"""An organization's past alerts, newest first, a page at a time."""

from __future__ import annotations

import uuid

from dooservice_kernel.paging import PageCursor

from .repository import AlertRepository
from .schemas import AlertHistoryPage, AlertResponse


class AlertHistory:
    def __init__(self) -> None:
        self.alerts = AlertRepository()

    async def page(
        self,
        org_id: uuid.UUID,
        before: str | None,
        limit: int,
        agent_id: uuid.UUID | None,
        project_id: uuid.UUID | None,
    ) -> AlertHistoryPage:
        cursor = PageCursor.after(before)
        found = await self.alerts.history_for_orgs([org_id], limit + 1, agent_id, project_id, cursor)
        shown = found[:limit]
        last = shown[-1] if len(found) > limit else None
        return AlertHistoryPage(
            items=await AlertResponse.many(shown),
            next_before=PageCursor(moment=last.occurred_at, key=last.id).encoded() if last else None,
        )
