from __future__ import annotations

from datetime import datetime
from typing import Protocol

from dooservice_orchestrator.modules.agents.domain import Agent, AgentPk


class AgentRecords(Protocol):
    """The servers this module issues identities to, and where it writes when it did.

    The agents module provides its repository here, so issuing credentials never imports
    the agents module's behaviour.
    """

    async def find_by_agent_id(self, agent_id: str) -> Agent | None: ...

    async def list_all(self) -> list[Agent]: ...

    async def record_credentials(
        self, agent_pk: AgentPk, issued_at: datetime, public_key: str | None = None
    ) -> None: ...
