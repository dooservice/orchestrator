from __future__ import annotations

from typing import Annotated, Protocol
import uuid

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.modules.agents.domain import Agent

from .domain import Job


class JobOutcomePort(Protocol):
    """What a finished job changed belongs to the module that owns it; the results listener only reports.

    `result` is the agent's answer for a completed job and None for a failed one.
    """

    async def settled(self, job: Job, result: dict | None) -> None: ...


class AgentVersionGate(Protocol):
    """Refuses a job the agent is too old to run; the agents module's releases."""

    async def ensure_supported(self, agent_pk: uuid.UUID, agent_id: str, kind: str) -> None: ...


class JobAgents(Protocol):
    """The servers jobs are sent to, as the jobs module reads them; the agents' repository."""

    async def get(self, agent_pk: uuid.UUID) -> Agent: ...

    async def names_of(self, agent_pks: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...

    async def list_owned_by(self, org_id: uuid.UUID) -> list[Agent]: ...


class RenewedImagePort(Protocol):
    """Writes down the image a renewal job reports, before the job shows as completed."""

    async def take(self, agent_pk: uuid.UUID, result: dict) -> None: ...


class SubmoduleReportsPort(Protocol):
    """Writes down the submodules a job that brought code reports, before the job shows as completed."""

    async def take(self, environment_id: str, result: dict) -> None: ...


class NoSubmoduleReports:
    """Stands in until the addons module provides the real one, and stays when it is off."""

    async def take(self, environment_id: str, result: dict) -> None:
        return None


class CreationRoom(Protocol):
    """Lets go of the memory held for an environment whose creation failed; the resources
    module's capacity. A name that is not an environment id was never held."""

    async def forget(self, environment_id: str) -> None: ...


class EnvironmentProjects(Protocol):
    """The project an environment belongs to, as its usage last recorded it; the resources module's."""

    async def project_of(self, environment_id: str) -> uuid.UUID | None: ...


class JobAgentsRequest:
    @staticmethod
    def provide(request: Request) -> JobAgents:
        return Ports.of(request.app).get(JobAgents)


JobAgentsDep = Annotated[JobAgents, Depends(JobAgentsRequest.provide)]


class EnvironmentProjectsRequest:
    @staticmethod
    def provide(request: Request) -> EnvironmentProjects:
        return Ports.of(request.app).get(EnvironmentProjects)


EnvironmentProjectsDep = Annotated[EnvironmentProjects, Depends(EnvironmentProjectsRequest.provide)]
