"""Alert audience: owners and admins at their chosen level, plus confirmed added addresses."""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.alerts.domain import AlertSeverity
from dooservice_orchestrator.modules.orgs.api import OrganizationRepository

from .domain import AlertAddress, AlertLevel
from .models import AlertMemberLevelModel, AlertRecipientModel


class OrgAudience:
    def __init__(self, orgs: OrganizationRepository) -> None:
        self.orgs = orgs

    async def everyone(self, org_id: uuid.UUID) -> list[AlertAddress]:
        levels = {row.user_id: AlertLevel(row.level) for row in await AlertMemberLevelModel.filter(org_id=org_id)}
        people = [
            AlertAddress(email, language, levels.get(user_id, AlertLevel.ALL))
            for user_id, _, email, language, _ in await self.orgs.operator_people(org_id)
        ]
        added = await AlertRecipientModel.filter(org_id=org_id, confirmed_at__isnull=False).order_by("email")
        known = {person.address for person in people}
        return people + [
            AlertAddress(row.email, row.language, AlertLevel(row.level), row.token)
            for row in added
            if row.email not in known
        ]

    async def recipients(self, org_id: uuid.UUID, severity: AlertSeverity | None) -> list[AlertAddress]:
        return [person for person in await self.everyone(org_id) if person.level.hears(severity)]
