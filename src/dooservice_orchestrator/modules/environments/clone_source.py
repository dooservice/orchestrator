"""Whether a server's agent can clone from a backup.

An agent that cannot ignores the backup and clones the live environment instead, so such a
server is refused before anything is dispatched.
"""

from __future__ import annotations

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_protocol import AgentCapability

from .errors import CloneFromBackupUnsupportedError


class CloneFromBackup:
    @staticmethod
    def ensure_possible(agent: Agent) -> None:
        if not agent.can(AgentCapability.CLONE_FROM_BACKUP):
            raise CloneFromBackupUnsupportedError(agent.agent_id)
