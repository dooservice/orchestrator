from __future__ import annotations

import logging
import uuid

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_protocol.jobs import JobKind

log = logging.getLogger(__name__)


class WorkerDispatcher:
    def __init__(self, transport: JobTransport, dispatcher: JobDispatcher, projects: ProjectRepository) -> None:
        self.transport = transport
        self.dispatcher = dispatcher
        self.projects = projects
        self.agents = AgentRepository()

    async def set_workers(self, project_id: uuid.UUID, workers: int) -> None:
        """Production only: development environments do not serve customers. Silent without a production
        environment, since provisioning reads the count when it is created.
        """
        mapping = await self.projects.get(project_id)
        agent = await self.agents.get(mapping.agent_id)

        reply = await AgentQueries(self.transport).environments(agent.agent_id, mapping.project_name, project_id)
        production = reply.production()
        if production is None:
            log.info("project %s has no production environment yet; %s workers contracted", project_id, workers)
            return

        await self.dispatcher.dispatch(
            agent.id,
            agent.agent_id,
            str(JobKind.ENV_UPDATE_WORKERS),
            {"environment_id": str(production.id), "workers": workers},
            mapping.user_id,
        )
