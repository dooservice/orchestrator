from __future__ import annotations

import uuid

from tortoise.queryset import QuerySet

from .models import AlertDeliveryModel, AlertModel


class AlertForgetting:
    async def server(self, agent_pk: uuid.UUID) -> None:
        await self.events(AlertModel.filter(agent_id=agent_pk))

    async def organization(self, org_id: uuid.UUID) -> None:
        await self.events(AlertModel.filter(org_id=org_id))

    @staticmethod
    async def events(query: QuerySet[AlertModel]) -> None:
        event_ids = [event.id for event in await query.only("id")]
        await AlertDeliveryModel.filter(alert_id__in=event_ids).delete()
        await AlertModel.filter(id__in=event_ids).delete()
