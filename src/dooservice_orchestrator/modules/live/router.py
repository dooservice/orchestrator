from __future__ import annotations

from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId, UserRepositoryDep, UserResponse
from dooservice_orchestrator.modules.orgs.api import OrgMemberRepositoryDep, OrgResponse, OrgServiceDep

from .dependencies import LiveCredentialsDep
from .schemas import BootstrapResponse, LiveCredentialsResponse


class LiveController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/me", tags=["live"])
        self.router.add_api_route("/bootstrap", self.bootstrap, methods=["GET"], response_model=BootstrapResponse)
        self.router.add_api_route("/live", self.renew, methods=["POST"], response_model=LiveCredentialsResponse)

    async def bootstrap(
        self, user_id: CurrentUserId, users: UserRepositoryDep, orgs: OrgServiceDep, live: LiveCredentialsDep
    ) -> BootstrapResponse:
        memberships = await orgs.list_for_user(user_id)
        return BootstrapResponse(
            user=UserResponse.from_user(await users.get(user_id)),
            orgs=[OrgResponse.from_org(organization, role) for organization, role in memberships],
            live=live.issue(user_id, [organization.id for organization, _ in memberships]),
        )

    async def renew(
        self, user_id: CurrentUserId, members: OrgMemberRepositoryDep, live: LiveCredentialsDep
    ) -> LiveCredentialsResponse:
        """Issued from the memberships of now, so one ended since the last credential is left out."""
        return live.issue(user_id, [member.org_id for member in await members.list_for_user(user_id)])
