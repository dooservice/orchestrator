"""Deletes each temporary copy when its day is up, and withdraws its name a week later.

The server is asked first: a copy that never finished or is already gone is only forgotten,
and nothing but a development environment is ever deleted here.
"""

from __future__ import annotations

import logging

from dooservice_kernel.events import Events
from dooservice_kernel.periodic import Periodic
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort
from dooservice_protocol import AgentCapability

from .constants import SWEEP_SECONDS
from .removal import EnvironmentRemoval
from .temporary import TemporaryCopies, TemporaryEnvironmentModel

log = logging.getLogger(__name__)


class TemporaryCopiesSweeper(Periodic):
    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.copies = TemporaryCopies()
        super().__init__("temporary copies sweep", self.sweep, every=SWEEP_SECONDS, first_after=SWEEP_SECONDS)

    async def sweep(self) -> None:
        for copy in await self.copies.expired():
            try:
                await self.end(copy)
            except Exception:
                log.warning("could not delete the temporary copy %s yet", copy.environment_id, exc_info=True)
        for copy in await self.copies.forgotten():
            await Ports.of(self.app).get(PlatformDomainsPort).retract(HostnameOwner.ENVIRONMENT, copy.environment_id)
            await self.copies.forget(copy.environment_id)

    async def end(self, copy: TemporaryEnvironmentModel) -> None:
        mapping = await ProjectRepository().find(copy.project_id)
        if mapping is None:
            await self.copies.forget(copy.environment_id)
            return
        agent = await AgentRepository().get(mapping.agent_id)
        ports = Ports.of(self.app)
        transport = ports.get(JobTransport)
        listed = await AgentQueries(transport).environments(agent.agent_id, mapping.project_name, copy.project_id)
        found = listed.find(copy.environment_id)
        if found is None or found.production:
            await self.copies.forget(copy.environment_id)
            return
        removal = EnvironmentRemoval(
            transport, ports.get(PlatformDomainsPort), ports.get(CodeReadingPort), ports.get(Events)
        )
        await removal.remove(
            agent.agent_id, str(copy.project_id), copy.environment_id, expired=agent.can(AgentCapability.STATUS_PAGES)
        )
        log.info("deleted the temporary copy %s of %s", copy.environment_id, mapping.project_name)
