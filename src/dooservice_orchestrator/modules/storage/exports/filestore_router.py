from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.nats_identity.api import AgentRequestsDep

from ..agent_scope import AgentScope
from ..dependencies import BackupStorageDep
from ..errors import StorageNotConfiguredError
from .filestore_place import FilestorePlace
from .filestore_schemas import (
    AgentFilestoreLinksResponse,
    AgentFilestoreListingResponse,
    AgentFilestoreRemovedResponse,
    AgentFilestoreRequest,
    AgentFilestoreUploadsResponse,
)
from .filestore_service import FilestoreStorage


class AgentFilestoreController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/agents/backup-storage", tags=["storage"])
        route = self.router.add_api_route
        route("/filestore/uploads", self.uploads, methods=["POST"], response_model=AgentFilestoreUploadsResponse)
        route("/filestore/downloads", self.downloads, methods=["POST"], response_model=AgentFilestoreLinksResponse)
        route("/filestore/listing", self.listing, methods=["POST"], response_model=AgentFilestoreListingResponse)
        route("/filestore/deletions", self.deletions, methods=["POST"], response_model=AgentFilestoreRemovedResponse)

    @staticmethod
    async def org_or_none(
        request: Request, credential: str, requests: AgentRequestsDep, environment_id: str = "", backup_id: str = ""
    ) -> uuid.UUID | None:
        """None for an unclaimed agent; another server's environment or backup is refused (`AgentScope`)."""
        agent = await requests.agent_of(request, credential)
        if agent is None or agent.owner_org_id is None:
            return None
        await AgentScope(agent).ensure(environment_id, backup_id)
        return agent.owner_org_id

    @classmethod
    async def org_of(
        cls,
        request: Request,
        credential: str,
        requests: AgentRequestsDep,
        environment_id: str = "",
        backup_id: str = "",
    ) -> uuid.UUID:
        org_id = await cls.org_or_none(request, credential, requests, environment_id, backup_id)
        if org_id is None:
            raise StorageNotConfiguredError()
        return org_id

    async def uploads(
        self,
        data: AgentFilestoreRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentFilestoreUploadsResponse:
        """No organization yet is a complete answer: its backups stay zips on the server."""
        org_id = await self.org_or_none(request, data.credential, requests, environment_id=data.environment_id)
        if org_id is None:
            return AgentFilestoreUploadsResponse(incremental=False, destinations=[])
        await FilestorePlace(org_id, data).ensure()
        reply = await FilestoreStorage(storage, org_id, data).uploads()
        return AgentFilestoreUploadsResponse(**reply)

    async def downloads(
        self,
        data: AgentFilestoreRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentFilestoreLinksResponse:
        org_id = await self.org_of(request, data.credential, requests, environment_id=data.environment_id)
        await FilestorePlace(org_id, data).ensure()
        return AgentFilestoreLinksResponse(urls=await FilestoreStorage(storage, org_id, data).downloads())

    async def listing(
        self,
        data: AgentFilestoreRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentFilestoreListingResponse:
        """For an agent that lost its own record of what a destination holds."""
        org_id = await self.org_of(request, data.credential, requests, environment_id=data.environment_id)
        await FilestorePlace(org_id, data).ensure()
        return AgentFilestoreListingResponse(files=await FilestoreStorage(storage, org_id, data).listing())

    async def deletions(
        self,
        data: AgentFilestoreRequest,
        storage: BackupStorageDep,
        request: Request,
        requests: AgentRequestsDep,
    ) -> AgentFilestoreRemovedResponse:
        org_id = await self.org_of(request, data.credential, requests, environment_id=data.environment_id)
        await FilestorePlace(org_id, data).ensure()
        return AgentFilestoreRemovedResponse(removed=await FilestoreStorage(storage, org_id, data).removed())
