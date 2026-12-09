"""The server removes its own leftovers; the orchestrator then withdraws the names of the
environments it no longer has. A round with nothing due is not recorded."""

from __future__ import annotations

import msgspec

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import CollectorReport, CollectorTrigger, JobKind

from .constants import ROUND_TIMEOUT_SECONDS
from .models import CollectorRunModel
from .orphans import OrphanNames
from .repository import CollectorRuns
from .wanted import WantedOf


class CollectorService:
    def __init__(self, transport: JobTransport, orphans: OrphanNames) -> None:
        self.transport = transport
        self.orphans = orphans

    async def run(self, agent: Agent, trigger: CollectorTrigger) -> CollectorRunModel | None:
        wanted = await WantedOf.server(agent, now=trigger == CollectorTrigger.MANUAL)
        answer = await self.transport.request_agent(
            agent.agent_id, str(JobKind.COLLECTOR_RUN), msgspec.to_builtins(wanted), timeout=ROUND_TIMEOUT_SECONDS
        )
        report = msgspec.convert(answer, CollectorReport)
        if not report.ran and not report.halted:
            return None
        removed = list(report.removed)
        if report.ran:
            removed += await self.orphans.withdraw(agent, report.environment_ids)
        return await CollectorRuns.add(agent.id, trigger, removed, report.halted)
