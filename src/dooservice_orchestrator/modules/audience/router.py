from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole

from .dependencies import AudienceDep
from .schemas import (
    AddAlertRecipientRequest,
    AlertAudienceResponse,
    AlertLevelRequest,
    AlertMemberResponse,
    AlertRecipientResponse,
    AlertTestResponse,
)


class AudienceController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/alerts", tags=["alerts"])
        route = self.router.add_api_route
        route("/audience", self.show, methods=["GET"], response_model=AlertAudienceResponse)
        route("/audience/me", self.set_mine, methods=["PUT"], status_code=204)
        route("/audience", self.add, methods=["POST"], status_code=201, response_model=AlertRecipientResponse)
        route("/audience/{recipient_id}", self.change, methods=["PATCH"], status_code=204)
        route("/audience/{recipient_id}", self.remove, methods=["DELETE"], status_code=204)
        route("/test", self.test, methods=["POST"], response_model=AlertTestResponse)

    async def show(self, user_id: CurrentUserId, orgs: OrgServiceDep, audience: AudienceDep, org_id: uuid.UUID):
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        members = await audience.members(access.org_id)
        added = await audience.added(access.org_id)
        return AlertAudienceResponse(
            members=[AlertMemberResponse.of(member, user_id) for member in members],
            added=[AlertRecipientResponse.of(row) for row in added],
        )

    async def set_mine(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        audience: AudienceDep,
        org_id: uuid.UUID,
        body: AlertLevelRequest,
    ) -> None:
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        await audience.set_member_level(access.org_id, user_id, body.level)

    async def add(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        audience: AudienceDep,
        org_id: uuid.UUID,
        body: AddAlertRecipientRequest,
    ) -> AlertRecipientResponse:
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        row = await audience.add(access.org_id, access.org.name, body.email, body.level, body.language)
        return AlertRecipientResponse.of(row)

    async def change(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        audience: AudienceDep,
        org_id: uuid.UUID,
        recipient_id: uuid.UUID,
        body: AlertLevelRequest,
    ) -> None:
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        await audience.change(access.org_id, recipient_id, body.level)

    async def remove(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        audience: AudienceDep,
        org_id: uuid.UUID,
        recipient_id: uuid.UUID,
    ) -> None:
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        await audience.remove(access.org_id, recipient_id)

    async def test(self, user_id: CurrentUserId, orgs: OrgServiceDep, audience: AudienceDep, org_id: uuid.UUID):
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        return AlertTestResponse(sent=await audience.test(access.org_id, access.org.name))
