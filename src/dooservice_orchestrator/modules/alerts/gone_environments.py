"""Close, without mailing, environment alerts whose environment no server reports any more.

There is no environments table: the rows of `usage_current` are the environments that exist.
"""

from __future__ import annotations

import logging

from dooservice_orchestrator.modules.resources.api import UsageRepository

from .domain import AlertScope
from .models import AlertModel
from .repository import AlertRepository

log = logging.getLogger(__name__)


class GoneEnvironments:
    def __init__(self, alerts: AlertRepository) -> None:
        self.alerts = alerts

    async def close(self) -> None:
        reported = await UsageRepository.reported_environment_ids()
        query = AlertModel.filter(scope=str(AlertScope.ENVIRONMENT)).exclude(environment_id__in=reported)
        for opened in (await self.alerts.still_open(query)).values():
            await self.alerts.resolve(opened)
            log.info("closed the %s alert of %s, an environment no longer reported", opened.kind, opened.subject)
