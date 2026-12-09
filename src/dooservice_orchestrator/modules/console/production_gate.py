from __future__ import annotations

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import AgentCapability, ConsoleTool

from .policy import ConsolePolicies, ConsolePolicy
from .production_errors import (
    ConsoleProductionAiOffError,
    ConsoleProductionNotAllowedError,
    ConsoleProductionUnsupportedError,
)


class ProductionConsoleGate:
    def __init__(self, policies: ConsolePolicies | None = None) -> None:
        self.policies = policies or ConsolePolicies()

    async def admit(self, access: ProjectAccess, tool: ConsoleTool, agent: Agent) -> ConsolePolicy:
        if Permission.ENVIRONMENT_CONSOLE_PRODUCTION not in access.membership.permissions:
            raise ConsoleProductionNotAllowedError()
        policy = await self.policies.of(access.mapping.org_id) if access.mapping.org_id else ConsolePolicy()
        if tool.is_ai and not policy.production_ai:
            raise ConsoleProductionAiOffError()
        if not agent.can(AgentCapability.PRODUCTION_CONSOLE):
            raise ConsoleProductionUnsupportedError(access.agent_id)
        return policy
