"""Running the retention policy across the fleet.

The policy lives on the agent, the only side that knows which backups exist; this asks
each agent to apply it, as a dry run by default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import AgentCapability, JobKind

from ..constants import RETENTION_TIMEOUT_SECONDS

log = logging.getLogger(__name__)


@dataclass
class Pruning:
    dry_run: bool = True
    environments: int = 0
    retired: int = 0
    freed_bytes: int = 0
    unreachable: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)
    too_old: list[str] = field(default_factory=list)
    forgotten: int = 0

    @property
    def freed_gb(self) -> float:
        return self.freed_bytes / 1024**3

    def summary(self) -> str:
        verb = "would retire" if self.dry_run else "retired"
        parts = [f"{self.environments} environments", f"{verb} {self.retired} backups ({self.freed_gb:.1f} GB)"]
        if self.unreachable:
            parts.append(f"{len(self.unreachable)} unreachable")
        if self.refused:
            parts.append(f"{len(self.refused)} refused")
        if self.forgotten:
            parts.append(f"{'would forget' if self.dry_run else 'forgot'} {self.forgotten} history records")
        if self.too_old:
            parts.append(f"{len(self.too_old)} on an agent too old to purge")
        return ", ".join(parts)


class FleetPruning:
    def __init__(self, transport: JobTransport, agents: AgentRepository) -> None:
        self.transport = transport
        self.agents = agents

    async def run(self, dry_run: bool = True, org_id: str = "", forget_history: bool = False) -> Pruning:
        """`forget_history` goes only to agents that announce they understand it.

        An older agent would ignore the flag, and the report would describe something else.
        """
        outcome = Pruning(dry_run=dry_run)
        agents = {agent.id: agent for agent in await self.agents.list_all()}
        for row in await UsageRepository.readings(org_id):
            agent = agents.get(row.agent_id)
            if agent is None:
                continue
            outcome.environments += 1
            if forget_history and not agent.can(AgentCapability.BACKUP_HISTORY):
                outcome.too_old.append(str(row.environment_id))
                continue
            await self.prune(agent.agent_id, str(row.environment_id), dry_run, forget_history, outcome)
        log.info("Retention sweep: %s", outcome.summary())
        return outcome

    async def prune(
        self,
        agent_id: str,
        environment_id: str,
        dry_run: bool,
        forget_history: bool,
        outcome: Pruning,
    ) -> None:
        try:
            reply = await self.transport.request_agent(
                agent_id,
                str(JobKind.BACKUP_RETENTION),
                {
                    "environment_id": environment_id,
                    "dry_run": dry_run,
                    "forget_history": forget_history,
                },
                timeout=RETENTION_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            outcome.unreachable.append(environment_id)
            return
        except Exception as error:
            message = str(error)
            if "no responders" in message.lower() or "timeout" in message.lower():
                outcome.unreachable.append(environment_id)
            else:
                outcome.refused[environment_id] = message
            return

        outcome.retired += int(reply.get("retired", 0))
        outcome.freed_bytes += int(reply.get("bytes", 0))
        outcome.forgotten += int(reply.get("forgotten", 0))
