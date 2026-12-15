"""Servers: listing and releasing them, the fleet against the platform, finishing a removal."""

from __future__ import annotations

import logging
import uuid

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.releases.fleet import FleetReport
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.api import NatsJobTransport
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.service import JobDispatcher
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.projects.repository import ProjectRepository
from dooservice_orchestrator.modules.storage.models import BackupCopyModel
from dooservice_orchestrator.modules.storage.vault.generations import VaultFolders
from dooservice_protocol import JobKind

log = logging.getLogger(__name__)


class AgentsCommands:
    async def agents(self, *, release: str = "", list_all: bool = False) -> None:
        """See every registered server, and unclaim one.

        Not an HTTP route on purpose: it spans organizations, so it requires a shell on the
        orchestrator's server.

        Args:
            release: Agent id to return to unclaimed.
            list_all: Show every registered agent and who owns it.
        """
        config = OrchestratorSettings.load()
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            agents = AgentRepository()
            if release:
                found = await agents.find_by_agent_id(release)
                if found is None:
                    print(f"No agent registered as {release!r}.")
                    return
                await agents.set_ownership(found.id, AgentOwnership.UNCLAIMED, None)
                print(f"{release} is now unclaimed.")
                return

            for agent in await agents.list_all():
                owner = str(agent.ownership)
                if agent.owner_org_id is not None:
                    owner = f"{owner} ({agent.owner_org_id})"
                state = "online" if agent.online else "offline"
                print(f"  {agent.agent_id:<24} {agent.region:<10} {owner:<24} {state}")
        finally:
            await engine.close()

    async def fleet(self) -> None:
        """Every server against the published platform: where it is, and what is in its way."""
        config = OrchestratorSettings.load()
        releases = AgentReleases(config.section(AgentsConfig))
        await releases.refresh()
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            for line in FleetReport(releases.current).lines(await AgentRepository().list_all()):
                print(line)
        finally:
            await engine.close()

    async def retire_project(self, agent: str, project_id: str, *, apply: bool = False) -> None:
        """Have a server finish removing a project the orchestrator no longer has.

        Args:
            agent: The server's name, as `agents` lists it.
            project_id: The project's id, as the server reports it.
            apply: Send the removal. Without it, only says what would be removed.
        """
        config = OrchestratorSettings.load()
        wanted = uuid.UUID(project_id)
        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        await engine.init()
        try:
            if await ProjectRepository().find(wanted) is not None:
                print("That project still exists here: remove it from the panel. Nothing was sent.")
                return
            server = next((row for row in await AgentRepository().list_all() if row.name == agent), None)
            copy = await BackupCopyModel.filter(project_id=wanted).first()
            name = VaultFolders.unfoldered(copy.object_key).split("/")[1] if copy else ""
            if server is None or not name:
                print("No such server, or no record of that project's name. Nothing was sent.")
                return
            print(f"Project {name} ({wanted}) on {server.name}")
            if not apply:
                print("Nothing was sent. Pass --apply to remove it from the server; there is no undo.")
                return
            await transport.connect()
            releases = AgentReleases(config.section(AgentsConfig))
            job = await JobDispatcher(transport, JobRepository(), releases).dispatch(
                server.id,
                server.agent_id,
                str(JobKind.PROJECT_DELETE),
                {"project_id": str(wanted), "name": name},
                user_id=None,
            )
            log.warning("operator asked %s to finish removing project %s", server.name, name)
            print(f"Sent: job {job}")
        finally:
            await transport.close()
            await engine.close()
