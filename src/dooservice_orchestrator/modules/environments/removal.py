"""Deleting an environment, then what pointed at it.

Records go only after the environment is gone, so a running instance never sits behind a name
that resolves nowhere: a deletion asked from the panel is a job, concluded when its result
arrives; the sweeper's waits for the server's answer. Only the name this platform published
is withdrawn: names the agent reports, custom domains included, are never removed here. An
expired temporary copy on a server with status pages keeps its name for a week; the sweeper
withdraws it then. Every module forgets the environment on `EnvironmentRemoved`, except the job
history and the MCP jobs that count against quotas.
"""

from __future__ import annotations

import uuid

from dooservice_kernel.events import Events

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort
from dooservice_orchestrator.modules.resources.api import AgentCapacity, UsageRepository
from dooservice_protocol.jobs import JobKind

from .constants import DELETE_TIMEOUT_SECONDS
from .events import EnvironmentRemoved
from .snapshots import EnvironmentSnapshots
from .temporary import TemporaryCopies


class EnvironmentRemoval:
    def __init__(
        self, transport: JobTransport, domains: PlatformDomainsPort, code_reading: CodeReadingPort, events: Events
    ) -> None:
        self.transport = transport
        self.domains = domains
        self.code_reading = code_reading
        self.events = events

    async def remove(self, agent_id: str, project_id: str, environment_id: str, expired: bool = False) -> dict:
        result = await self.transport.request_agent(
            agent_id,
            str(JobKind.ENV_DELETE),
            {"project_id": project_id, "environment_id": environment_id, "expired": expired},
            timeout=DELETE_TIMEOUT_SECONDS,
        )
        await self.conclude(uuid.UUID(project_id), environment_id, expired)
        return result

    async def conclude(self, project_id: uuid.UUID, environment_id: str, expired: bool = False) -> None:
        """Once the server deleted it: what this side kept of the environment goes."""
        await UsageRepository().forget_environment(environment_id)
        await AgentCapacity().forget(environment_id)
        await self.code_reading.forget_environment(environment_id)
        await EnvironmentSnapshots().forget(environment_id)
        if expired:
            await TemporaryCopies().end(environment_id)
        else:
            await self.domains.retract(HostnameOwner.ENVIRONMENT, environment_id)
            await TemporaryCopies().forget(environment_id)
        await self.events.publish(EnvironmentRemoved(project_id, environment_id))
