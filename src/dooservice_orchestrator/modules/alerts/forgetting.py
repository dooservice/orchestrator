from __future__ import annotations

import uuid

from tortoise.queryset import QuerySet

from .models import AlertDeliveryModel, AlertModel, WeeklyReportModel


class AlertForgetting:
    async def server(self, agent_pk: uuid.UUID) -> None:
        await self.events(AlertModel.filter(agent_id=agent_pk))

    async def organization(self, org_id: uuid.UUID) -> None:
        await self.events(AlertModel.filter(org_id=org_id))
        await WeeklyReportModel.filter(org_id=org_id).delete()

    async def environments(self, environment_ids: frozenset[str]) -> None:
        await self.events(AlertModel.filter(environment_id__in=list(environment_ids)))

    @staticmethod
    async def events(query: QuerySet[AlertModel]) -> None:
        event_ids = [event.id for event in await query.only("id")]
        await AlertDeliveryModel.filter(alert_id__in=event_ids).delete()
        await AlertModel.filter(id__in=event_ids).delete()
