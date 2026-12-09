from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.agents.errors import AgentNotFoundError
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.orgs.api import OrgAdminAccess

from .dependencies import CertificateServiceDep
from .schemas import CertificateResponse


class PrivateServerLookup:
    @staticmethod
    async def server_of(agent_pk: uuid.UUID, org_id: uuid.UUID) -> Agent:
        """Another organization's server is not found rather than forbidden."""
        agent = await AgentRepository().get(agent_pk)
        if agent.owner_org_id != org_id:
            raise AgentNotFoundError(str(agent_pk))
        return agent


class CertificatesController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/servers/{agent_pk}/certificate", tags=["certificates"])
        self.router.add_api_route("", self.show, methods=["GET"], response_model=CertificateResponse)
        self.router.add_api_route("", self.issue, methods=["POST"], response_model=CertificateResponse)

    async def show(
        self, agent_pk: uuid.UUID, access: OrgAdminAccess, certificates: CertificateServiceDep
    ) -> CertificateResponse:
        agent = await PrivateServerLookup.server_of(agent_pk, access.org_id)
        current = await certificates.certificates.find(agent.id)
        expected = await PublishedHostnameRepository.fqdns_for_agent(agent.id)
        return CertificateResponse.of(agent, current, expected)

    async def issue(
        self, agent_pk: uuid.UUID, access: OrgAdminAccess, certificates: CertificateServiceDep
    ) -> CertificateResponse:
        agent = await PrivateServerLookup.server_of(agent_pk, access.org_id)
        expected = await PublishedHostnameRepository.fqdns_for_agent(agent.id)
        current = await certificates.issue(agent, expected)
        return CertificateResponse.of(agent, current, expected)
