from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .agent_requests import AgentRequests
from .ports import AgentRecords
from .service import CredentialService


class NatsIdentityDependencies:
    @staticmethod
    def provide_credential_service(request: Request) -> CredentialService:
        return Ports.of(request.app).get(CredentialService)

    @staticmethod
    def provide_agent_requests(request: Request) -> AgentRequests:
        ports = Ports.of(request.app)
        return AgentRequests(ports.get(CredentialService), ports.get(AgentRecords))

    @staticmethod
    def provide_agent_records(request: Request) -> AgentRecords:
        return Ports.of(request.app).get(AgentRecords)


CredentialServiceDep = Annotated[CredentialService, Depends(NatsIdentityDependencies.provide_credential_service)]
AgentRequestsDep = Annotated[AgentRequests, Depends(NatsIdentityDependencies.provide_agent_requests)]
AgentRecordsDep = Annotated[AgentRecords, Depends(NatsIdentityDependencies.provide_agent_records)]
