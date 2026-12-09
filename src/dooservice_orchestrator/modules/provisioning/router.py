from __future__ import annotations

import uuid
from zoneinfo import available_timezones

from fastapi import APIRouter

from dooservice_orchestrator.modules.orgs.api import OrgAdminAccess, OrgMemberAccess

from .dependencies import ServerProvisioningDep
from .domain import CloudName
from .schemas import (
    CloudCatalogResponse,
    CloudCredentialResponse,
    CloudServerResponse,
    CloudsResponse,
    LaunchServerRequest,
    ProvisionedServerResponse,
    SaveCloudCredentialRequest,
    StatusReply,
)


class CloudCredentialsController:
    """No route returns a saved key, not even masked; it is never loaded into a response model."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/clouds", tags=["provisioning"])
        self.router.add_api_route("", self.show, methods=["GET"], response_model=CloudsResponse)
        self.router.add_api_route("/{cloud}", self.save, methods=["PUT"], response_model=CloudCredentialResponse)
        self.router.add_api_route("/{cloud}", self.forget, methods=["DELETE"], response_model=StatusReply)
        self.router.add_api_route(
            "/{cloud}/catalog", self.catalog, methods=["GET"], response_model=CloudCatalogResponse
        )
        self.router.add_api_route(
            "/{cloud}/servers", self.inventory, methods=["GET"], response_model=list[CloudServerResponse]
        )

    async def show(self, access: OrgMemberAccess, provisioning: ServerProvisioningDep) -> CloudsResponse:
        return CloudsResponse(
            clouds=list(provisioning.clouds()),
            credentials=[
                CloudCredentialResponse.of(credential)
                for credential in await provisioning.credentials.list_for_org(access.org_id)
            ],
        )

    async def save(
        self,
        cloud: CloudName,
        data: SaveCloudCredentialRequest,
        access: OrgAdminAccess,
        provisioning: ServerProvisioningDep,
    ) -> CloudCredentialResponse:
        saved = await provisioning.save_credential(access.org_id, cloud, data.token, data.label, access.user_id)
        return CloudCredentialResponse.of(saved)

    async def forget(
        self, cloud: CloudName, access: OrgAdminAccess, provisioning: ServerProvisioningDep
    ) -> StatusReply:
        """Machines already running in that account are left untouched."""
        await provisioning.credentials.forget(access.org_id, cloud)
        return StatusReply()

    async def catalog(
        self, cloud: CloudName, access: OrgMemberAccess, provisioning: ServerProvisioningDep
    ) -> CloudCatalogResponse:
        return CloudCatalogResponse.of(await provisioning.catalog(access.org_id, cloud))

    async def inventory(
        self, cloud: CloudName, access: OrgMemberAccess, provisioning: ServerProvisioningDep
    ) -> list[CloudServerResponse]:
        """Open to any member, not only admins: what the organization pays for is not secret."""
        return [CloudServerResponse.of(server) for server in await provisioning.inventory(access.org_id, cloud)]


class ProvisionedServersController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/cloud-servers", tags=["provisioning"])
        self.router.add_api_route(
            "", self.list_servers, methods=["GET"], response_model=list[ProvisionedServerResponse]
        )
        self.router.add_api_route(
            "", self.launch, methods=["POST"], status_code=201, response_model=ProvisionedServerResponse
        )
        self.router.add_api_route("/{server_id}", self.discard, methods=["DELETE"], response_model=StatusReply)

    async def list_servers(
        self, access: OrgMemberAccess, provisioning: ServerProvisioningDep
    ) -> list[ProvisionedServerResponse]:
        """Refreshes servers still coming up from the provider, since this is polled while one boots."""
        return [ProvisionedServerResponse.of(server) for server in await provisioning.track(access.org_id)]

    async def launch(
        self, data: LaunchServerRequest, access: OrgAdminAccess, provisioning: ServerProvisioningDep
    ) -> ProvisionedServerResponse:
        timezone = data.timezone if data.timezone in available_timezones() else ""
        server = await provisioning.launch(
            access.org_id, data.cloud, data.name, data.region, data.size, access.user_id, timezone
        )
        return ProvisionedServerResponse.of(server)

    async def discard(
        self, server_id: uuid.UUID, access: OrgAdminAccess, provisioning: ServerProvisioningDep
    ) -> StatusReply:
        await provisioning.discard(access.org_id, server_id)
        return StatusReply()
