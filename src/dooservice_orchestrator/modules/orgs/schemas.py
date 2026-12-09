from __future__ import annotations

from datetime import datetime
import uuid

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import DisplayName
from pydantic import Field

from dooservice_orchestrator.modules.identity.domain import User

from .domain import Organization, OrgMember, OrgRole, ProjectScope


class CreateOrgRequest(Schema):
    name: DisplayName


class UpdateOrgRequest(Schema):
    name: DisplayName | None = None


class OrgResponse(Schema):
    id: uuid.UUID
    name: str
    slug: str
    personal: bool
    role: OrgRole
    created_at: datetime

    @classmethod
    def from_org(cls, organization: Organization, role: OrgRole) -> OrgResponse:
        return cls(
            id=organization.id,
            name=organization.name,
            slug=organization.slug,
            personal=organization.personal,
            role=role,
            created_at=organization.created_at,
        )


class SetOrgMemberRoleRequest(Schema):
    role: OrgRole
    scope: ProjectScope | None = None


class SetMemberProjectsRequest(Schema):
    scope: ProjectScope
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    production_console: bool = False


class OrgMemberResponse(Schema):
    user_id: uuid.UUID
    role: OrgRole
    scope: ProjectScope
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    production_console: bool = False
    created_at: datetime
    email: str = ""
    display_name: str = ""
    avatar_url: str | None = None
    last_seen_at: datetime | None = None

    @classmethod
    def from_member(
        cls,
        member: OrgMember,
        user: User | None = None,
        project_ids: list[uuid.UUID] | None = None,
    ) -> OrgMemberResponse:
        return cls(
            user_id=member.user_id,
            role=member.role,
            scope=member.scope,
            project_ids=project_ids or [],
            production_console=member.production_console,
            created_at=member.created_at,
            email=user.email if user else "",
            display_name=user.display_name if user else "",
            avatar_url=user.avatar_url if user else None,
            last_seen_at=user.last_seen_at if user else None,
        )


class StatusReply(Schema):
    ok: bool = True
