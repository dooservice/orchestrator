"""Worker changes left for the maintenance window, applied once their server is in it."""

from __future__ import annotations

from datetime import UTC, datetime
import logging

from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.projects.api import ProjectRepository

from .models import ProjectResourcesModel
from .ports import WorkerPort
from .service import ProjectResources

log = logging.getLogger(__name__)


class WorkerChanges:
    def __init__(self, ports: Ports) -> None:
        self.ports = ports

    async def run(self) -> int:
        """A server offline is tried again on the next pass, still within or at the next window."""
        resources = ProjectResources(self.ports.get(WorkerPort))
        applied = 0
        for row in await ProjectResourcesModel.filter(pending_workers__not_isnull=True):
            mapping = await ProjectRepository().find(row.project_id)
            if mapping is None:
                continue
            agent = await AgentRepository().get(mapping.agent_id)
            if not agent.online or not agent.in_maintenance(datetime.now(UTC)):
                continue
            try:
                await resources.apply_pending(row)
                applied += 1
            except Exception:
                log.exception("could not apply %s workers to project %s", row.pending_workers, row.project_id)
        return applied
