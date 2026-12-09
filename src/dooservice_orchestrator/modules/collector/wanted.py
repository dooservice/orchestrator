from __future__ import annotations

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.environments.api import TemporaryCopies
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_protocol import CollectorWanted


class WantedOf:
    @staticmethod
    async def server(agent: Agent, now: bool) -> CollectorWanted:
        projects = await ProjectRepository().list_for_agent(agent.id)
        names = await PublishedHostnameRepository.list_for_agent(agent.id)
        environments = {row.owner_id for row in names if row.owner_kind == HostnameOwner.ENVIRONMENT}
        environments |= await TemporaryCopies().still_addressed([project.project_id for project in projects])
        return CollectorWanted(
            project_ids=[str(project.project_id) for project in projects],
            project_names=[project.project_name for project in projects if project.project_name],
            environment_ids=sorted(environments),
            hostnames=sorted({row.fqdn for row in names if row.fqdn}),
            now=now,
        )
