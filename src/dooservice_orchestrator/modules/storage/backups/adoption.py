"""Adopting backups uploaded by agents that held their own storage credentials.

Only the agent's own row knows where those objects are, so they are recorded here before
agents stop holding credentials. Environments come from the usage agents report, the only
inventory of environments kept on this side.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import uuid

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import BackupState, StorageType

from ..constants import QUERY_TIMEOUT_SECONDS
from ..service import BackupStorage

log = logging.getLogger(__name__)


@dataclass
class Adoption:
    """What was adopted, and what could not be.

    `unreachable` is kept apart from `refused`: an offline server comes back and a rerun
    finishes the job; a server that answered with an error needs somebody to look.
    """

    adopted: int = 0
    forgotten: int = 0
    skipped_local: int = 0
    skipped_gone: int = 0
    environments: int = 0
    unreachable: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{self.adopted} adopted", f"{self.environments} environments asked"]
        if self.forgotten:
            parts.insert(0, f"{self.forgotten} old rows cleared")
        if self.skipped_local:
            parts.append(f"{self.skipped_local} already on the server")
        if self.skipped_gone:
            parts.append(f"{self.skipped_gone} already retired")
        if self.unreachable:
            parts.append(f"{len(self.unreachable)} unreachable")
        if self.refused:
            parts.append(f"{len(self.refused)} refused")
        return ", ".join(parts)


class BackupAdoption:
    def __init__(
        self,
        storage: BackupStorage,
        transport: JobTransport,
        agents: AgentRepository,
        destination: str,
    ) -> None:
        self.storage = storage
        self.transport = transport
        self.agents = agents
        self.destination = destination

    async def run(self, rebuild: bool = False) -> Adoption:
        outcome = Adoption()
        if rebuild:
            outcome.forgotten = await self.storage.copies.forget_destination(self.destination)
        agents = {agent.id: agent.agent_id for agent in await self.agents.list_all()}
        for row in await UsageRepository.readings():
            agent_id = agents.get(row.agent_id)
            if agent_id is None:
                continue
            outcome.environments += 1
            await self.adopt_environment(agent_id, str(row.environment_id), row.org_id, outcome)
        log.info("Backup adoption: %s", outcome.summary())
        return outcome

    async def adopt_environment(self, agent_id: str, environment_id: str, org_id: uuid.UUID, outcome: Adoption) -> None:
        try:
            reply = await AgentQueries(self.transport).backups(agent_id, environment_id, timeout=QUERY_TIMEOUT_SECONDS)
        except TimeoutError:
            outcome.unreachable.append(environment_id)
            return
        except Exception as error:
            message = str(error)
            if "no responders" in message.lower() or "timeout" in message.lower():
                outcome.unreachable.append(environment_id)
            else:
                outcome.refused[environment_id] = message
                log.warning("%s refused to list the backups of %s: %s", agent_id, environment_id, message)
            return

        for backup in reply.backups:
            if backup.status is not BackupState.COMPLETED:
                outcome.skipped_gone += 1
                continue
            if backup.storage_type is not StorageType.S3:
                outcome.skipped_local += 1
                continue
            try:
                await self.storage.adopt(
                    org_id, str(backup.id), environment_id, self.destination, backup.filename, backup.size_bytes
                )
            except Exception as error:
                outcome.refused[str(backup.id)] = str(error)
                continue
            outcome.adopted += 1
