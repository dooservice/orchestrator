from __future__ import annotations

from collections.abc import Container
from typing import Protocol
import uuid

from dooservice_transport.protocol.messages import AgentHeartbeat

from .domain import AgentPk


class AgentAccessPort(Protocol):
    async def authorize_agent_delete(self, agent_pk: AgentPk, user_id: uuid.UUID) -> None: ...


class UsagePort(Protocol):
    """Usage arrives on the heartbeat, but what to do with it belongs to the resources module."""

    async def record(self, heartbeat: AgentHeartbeat, agent_pk: AgentPk) -> None: ...


class ServerDomainPort(Protocol):
    """Enrolment runs inside an installer where nobody can be asked, so a server's domain
    is derived here rather than left empty."""

    def domain_for_server(self, agent_id: str, taken: Container[str] = ()) -> str: ...


class NullServerDomainPort:
    def domain_for_server(self, agent_id: str, taken: Container[str] = ()) -> str:
        return ""
