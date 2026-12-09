"""Weekly restore tests of each production environment's newest good backup.

Run inside each server's maintenance window and time zone, one environment at a time,
until none is due or the window closes. A test that never comes back is kept as failed.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import AgentCapability, JobKind

from ..constants import VERIFY_TIMEOUT_SECONDS
from .check_rows import CheckRows
from .quiet_hours import QuietHours
from .restore_queue import RestoreQueue

log = logging.getLogger(__name__)


class RestoreTests:
    def __init__(self, transport: JobTransport, agents: AgentRepository) -> None:
        self.transport = transport
        self.agents = agents
        self.running: dict[str, asyncio.Task] = {}

    async def run(self, now: datetime) -> int:
        """Start the round of every server that is due, and say how many began.

        Started, not awaited: a round can take hours, and servers in other time zones should
        not wait for it.
        """
        started = 0
        for agent in await self.agents.list_all():
            busy = agent.agent_id in self.running and not self.running[agent.agent_id].done()
            able = agent.online and agent.can(AgentCapability.BACKUP_VERIFY)
            if busy or not able or not QuietHours.sunday(agent.update_schedule, now):
                continue
            environment_id = await RestoreQueue.next_for(agent.id, set())
            if environment_id:
                self.running[agent.agent_id] = asyncio.create_task(self.round(agent, environment_id))
                started += 1
        return started

    async def round(self, agent, environment_id: str) -> None:
        tested: set[str] = set()
        while environment_id:
            tested.add(environment_id)
            await self.test(agent.id, agent.agent_id, environment_id)
            if not QuietHours.sunday(agent.update_schedule, datetime.now(UTC)):
                return
            environment_id = await RestoreQueue.next_for(agent.id, tested)

    async def settle(self) -> None:
        await asyncio.gather(*self.running.values(), return_exceptions=True)
        self.running.clear()

    async def test(self, agent_pk, agent_id: str, environment_id: str) -> None:
        try:
            verdict = await self.transport.request_agent(
                agent_id,
                str(JobKind.BACKUP_VERIFY),
                {"environment_id": environment_id},
                timeout=VERIFY_TIMEOUT_SECONDS,
            )
        except Exception as error:
            log.warning("restore test of %s could not run: %r", environment_id, error)
            await CheckRows.unanswered(environment_id, agent_pk, error)
            return
        await CheckRows.record(environment_id, agent_pk, verdict)
        log.info("restore test of %s: %s", environment_id, "ok" if verdict.get("ok") else verdict)
