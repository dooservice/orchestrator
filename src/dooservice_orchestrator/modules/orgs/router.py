from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId, UserRepositoryDep

from .dependencies import OrgMemberProjectRepositoryDep, OrgMemberRepositoryDep, OrgServiceDep
from .domain import OrgRole
from .guards import OrgAdminAccess, OrgMemberAccess, OrgOwnerAccess
from .schemas import (
    CreateOrgRequest,
    OrgMemberResponse,
    OrgResponse,
    SetMemberProjectsRequest,
    SetOrgMemberRoleRequest,
    StatusReply,
    UpdateOrgRequest,
)


class OrgsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs", tags=["orgs"])
        self.router.add_api_route("", self.list_orgs, methods=["GET"], response_model=list[OrgResponse])
        self.router.add_api_route("", self.create_org, methods=["POST"], status_code=201, response_model=OrgResponse)
        self.router.add_api_route("/{org_id}", self.get_org, methods=["GET"], response_model=OrgResponse)
        self.router.add_api_route("/{org_id}", self.update_org, methods=["PATCH"], response_model=OrgResponse)
        self.router.add_api_route("/{org_id}", self.delete_org, methods=["DELETE"], response_model=StatusReply)

    async def list_orgs(self, user_id: CurrentUserId, orgs: OrgServiceDep) -> list[OrgResponse]:
        return [OrgResponse.from_org(organization, role) for organization, role in await orgs.list_for_user(user_id)]

    async def create_org(self, data: CreateOrgRequest, user_id: CurrentUserId, orgs: OrgServiceDep) -> OrgResponse:
        organization = await orgs.create(user_id, data.name)
        return OrgResponse.from_org(organization, OrgRole.OWNER)

    async def get_org(self, access: OrgMemberAccess) -> OrgResponse:
        return OrgResponse.from_org(access.org, access.role)

    async def update_org(self, data: UpdateOrgRequest, access: OrgAdminAccess, orgs: OrgServiceDep) -> OrgResponse:
        organization = access.org
        if data.name is not None:
            organization = await orgs.organizations.rename(access.org_id, data.name)
        return OrgResponse.from_org(organization, access.role)

    async def delete_org(self, access: OrgOwnerAccess, orgs: OrgServiceDep, audit: AuditTrailDep) -> StatusReply:
        await orgs.delete(access)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.ORG_DELETED,
            Subject(SubjectKind.ORG, str(access.org_id)),
            AuditScope(access.org_id),
            {"name": access.org.name},
        )
        return StatusReply()


class OrgMembersController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/members", tags=["orgs"])
        self.router.add_api_route("", self.list_members, methods=["GET"], response_model=list[OrgMemberResponse])
        self.router.add_api_route("/{member_id}", self.set_role, methods=["PUT"], response_model=OrgMemberResponse)
        self.router.add_api_route(
            "/{member_id}/projects", self.set_projects, methods=["PUT"], response_model=OrgMemberResponse
        )
        self.router.add_api_route("/{member_id}", self.remove_member, methods=["DELETE"], response_model=StatusReply)

    async def list_members(
        self,
        access: OrgMemberAccess,
        members: OrgMemberRepositoryDep,
        users: UserRepositoryDep,
        selected: OrgMemberProjectRepositoryDep,
    ) -> list[OrgMemberResponse]:
        roster = await members.list_for_org(access.org_id)
        people = {user.id: user for user in await users.list_by_ids([member.user_id for member in roster])}
        selections = await selected.list_for_org(access.org_id)
        return [
            OrgMemberResponse.from_member(
                member, people.get(member.user_id), sorted(selections.get(member.user_id, set()))
            )
            for member in roster
        ]

    async def set_role(
        self,
        member_id: uuid.UUID,
        data: SetOrgMemberRoleRequest,
        access: OrgAdminAccess,
        orgs: OrgServiceDep,
        users: UserRepositoryDep,
        audit: AuditTrailDep,
    ) -> OrgMemberResponse:
        member = await orgs.set_member_role(access, member_id, data.role, data.scope)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.MEMBER_ROLE_CHANGED,
            Subject(SubjectKind.MEMBER, str(member_id)),
            AuditScope(access.org_id),
            {"role": str(member.role), "scope": str(member.scope)},
        )
        return OrgMemberResponse.from_member(member, await users.get(member.user_id))

    async def set_projects(
        self,
        member_id: uuid.UUID,
        data: SetMemberProjectsRequest,
        access: OrgAdminAccess,
        orgs: OrgServiceDep,
        users: UserRepositoryDep,
        selected: OrgMemberProjectRepositoryDep,
        audit: AuditTrailDep,
    ) -> OrgMemberResponse:
        member = await orgs.set_member_projects(
            access, member_id, data.scope, data.project_ids, data.production_console
        )
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.MEMBER_ACCESS_CHANGED,
            Subject(SubjectKind.MEMBER, str(member_id)),
            AuditScope(access.org_id),
            {
                "scope": str(member.scope),
                "projects": len(data.project_ids),
                "production_console": member.production_console,
            },
        )
        return OrgMemberResponse.from_member(
            member,
            await users.get(member.user_id),
            sorted(await selected.list_for_member(access.org_id, member_id)),
        )

    async def remove_member(
        self,
        member_id: uuid.UUID,
        access: OrgAdminAccess,
        orgs: OrgServiceDep,
        audit: AuditTrailDep,
    ) -> StatusReply:
        await orgs.remove_member(access, member_id)
        await audit.record(
            Actor.user(access.user_id),
            AuditAction.MEMBER_REMOVED,
            Subject(SubjectKind.MEMBER, str(member_id)),
            AuditScope(access.org_id),
            {"left": member_id == access.user_id},
        )
        return StatusReply()
