"""Withdraws names in the zone, and those served from outside it, for environments the server no longer holds.

Temporary copies are left to their own sweeper, and recent names to settle. When most of a
server's names would go at once, the server's report is taken as wrong and none is withdrawn.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.environments.api import TemporaryCopies
from dooservice_protocol import LeftoverKind, Removed

from .constants import HALT_MINIMUM, HALT_SHARE, NAME_SETTLE


class OrphanNames:
    def __init__(self, domains: PlatformDomainsPort) -> None:
        self.domains = domains

    async def withdraw(self, agent: Agent, held: list[str]) -> list[Removed]:
        on_server = {self.normal(environment_id) for environment_id in held}
        copies = {self.normal(environment_id) for environment_id in await TemporaryCopies().environment_ids()}
        settled = datetime.now(UTC) - NAME_SETTLE
        names = [
            row
            for row in await PublishedHostnameRepository.list_for_agent(agent.id)
            if row.owner_kind == HostnameOwner.ENVIRONMENT and self.normal(row.owner_id) not in copies
        ]
        orphans = [row for row in names if self.normal(row.owner_id) not in on_server and row.created_at < settled]
        if len(orphans) >= HALT_MINIMUM and len(orphans) > HALT_SHARE * len(names):
            return []
        removed: list[Removed] = []
        for row in orphans:
            if await self.domains.retract(HostnameOwner.ENVIRONMENT, row.owner_id):
                removed.append(Removed(kind=LeftoverKind.RECORD, name=row.fqdn))
        return removed

    @staticmethod
    def normal(environment_id: str) -> str:
        try:
            return str(uuid.UUID(str(environment_id)))
        except ValueError:
            return str(environment_id)
