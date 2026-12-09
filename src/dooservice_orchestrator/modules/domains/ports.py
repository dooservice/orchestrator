from __future__ import annotations

from collections.abc import Container
from typing import Protocol
import uuid

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.projects.domain import ProjectAgent
from dooservice_protocol import EnvironmentMode

from .domain import HostnameOwner, Reconciliation


class PlatformDomainsPort(Protocol):
    """Published as a port so nothing outside this module reaches the DNS credentials."""

    @property
    def base_domain(self) -> str: ...

    def instance_domain(self, name: str) -> str: ...

    def domain_for_server(self, agent_id: str, taken: Container[str] = ()) -> str: ...

    def environment_name(self, project_name: str, mode: EnvironmentMode, environment_id: uuid.UUID) -> str: ...

    async def publish(
        self,
        label: str,
        target: str,
        owner_kind: HostnameOwner,
        owner_id: str,
        project_id: uuid.UUID | None = None,
        agent_pk: uuid.UUID | None = None,
        suffix: str = "",
    ) -> str: ...

    async def is_taken(self, label: str) -> bool: ...

    async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str: ...

    async def withdraw(self, fqdn: str) -> str: ...

    async def retract_project(self, project_id: uuid.UUID) -> list[str]: ...

    async def retract_agent(self, agent_pk: uuid.UUID) -> list[str]: ...

    async def republish_for_agent(self, agent_pk: uuid.UUID, target: str, suffix: str = "") -> list[str]: ...

    async def reconcile(
        self, addresses: dict[uuid.UUID, str], suffixes: dict[uuid.UUID, str] | None = None
    ) -> Reconciliation: ...

    async def close(self) -> None: ...


class ServerList(Protocol):
    """Every server, for the operator commands that walk the fleet; the agents' repository."""

    async def list_all(self) -> list[Agent]: ...


class ProjectList(Protocol):
    """Every project and the server it runs on; the projects' repository."""

    async def list_all(self) -> list[ProjectAgent]: ...
