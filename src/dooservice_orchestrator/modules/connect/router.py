"""Signed sign-in links to an environment's Odoo, recorded here rather than in the customer's database.

The host is taken from this orchestrator's own records, never from the agent's answer: the
agent runs on a customer's machine, and a link signed for a host it named would open
whatever Odoo answers there.
"""

from __future__ import annotations

from typing import Annotated
import uuid

from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Depends, Request

from dooservice_orchestrator.modules.access.domain import Permission, ProjectRole
from dooservice_orchestrator.modules.agents.api import AgentRepositoryDep
from dooservice_orchestrator.modules.audit.api import ProjectActionsDep
from dooservice_orchestrator.modules.audit.domain import AuditAction
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.environments.api import EnvironmentOwnership
from dooservice_orchestrator.modules.identity.api import UserRepositoryDep
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import AgentCapability, EnvironmentMode

from .errors import ConnectNoAddressError, ConnectProductionNeedsAdminError, ConnectUnavailableError
from .keys import ConnectKeys
from .link import ConnectLink
from .models import ConnectionModel
from .schemas import ConnectKeyResponse, ConnectLinkResponse

OwnedEnvConnect = Annotated[
    ProjectAccess, Depends(EnvironmentOwnership.require(ProjectGuard.require(Permission.ENVIRONMENT_CONSOLE)))
]


class ConnectController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["connect"])
        add = self.router.add_api_route
        add("/connect/public-key", self.public_key, methods=["GET"], response_model=ConnectKeyResponse)
        add(
            "/projects/{project_id}/environments/{environment_id}/connect",
            self.connect,
            methods=["POST"],
            response_model=ConnectLinkResponse,
        )

    async def public_key(self, request: Request) -> ConnectKeyResponse:
        """Unauthenticated on purpose: a public key the agents write into each odoo.conf."""
        return ConnectKeyResponse(public_key=Ports.of(request.app).get(ConnectKeys).public)

    async def connect(
        self,
        environment_id: str,
        request: Request,
        access: OwnedEnvConnect,
        agents: AgentRepositoryDep,
        users: UserRepositoryDep,
        transport: AppTransport,
        audit: ProjectActionsDep,
    ) -> ConnectLinkResponse:
        if not (await agents.get(access.agent_pk)).can(AgentCapability.CONNECT):
            raise ConnectUnavailableError()
        production = await EnvironmentOwnership.mode_of(access, environment_id, transport) is EnvironmentMode.PRODUCTION
        if production and access.membership.role is not ProjectRole.ADMIN:
            raise ConnectProductionNeedsAdminError()
        published = await PublishedHostnameRepository.find(HostnameOwner.ENVIRONMENT, environment_id)
        if published is None or published.project_id != access.project_id or published.agent_pk != access.agent_pk:
            raise ConnectNoAddressError()
        host = published.fqdn
        user = await users.get(access.user_id)
        await ConnectionModel.create(
            project_id=access.project_id,
            environment_id=environment_id,
            user_id=access.user_id,
            host=host,
            production=production,
        )
        link = ConnectLink(Ports.of(request.app).get(ConnectKeys)).to(host, user.email, uuid.UUID(environment_id))
        await audit.on_environment(
            access,
            AuditAction.CONNECT_SIGNED_IN,
            environment_id,
            {"mode": str(EnvironmentMode.PRODUCTION if production else EnvironmentMode.DEVELOPMENT)},
        )
        return ConnectLinkResponse(url=link)
