from __future__ import annotations

import logging

from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .constants import LISTED_TIMEOUT_SECONDS

log = logging.getLogger(__name__)


class LiveEnvironments:
    """A server that does not answer yields None: every environment following the branch is then taken as present."""

    def __init__(self, transport: JobTransport) -> None:
        self.transport = transport

    async def of(self, access: ProjectAccess) -> set[str] | None:
        try:
            listed = await AgentQueries(self.transport).environments(
                access.agent_id, access.mapping.project_name, access.project_id, timeout=LISTED_TIMEOUT_SECONDS
            )
        except Exception:
            log.info("webhook: %s did not list its environments", access.agent_id, exc_info=True)
            return None
        return {str(each.id) for each in listed.environments}
