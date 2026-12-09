from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import ClassVar
import uuid

import msgspec

OrgId = uuid.UUID


class OrgRole(StrEnum):
    """The single role vocabulary; there is no per-project role, reach comes from `ProjectScope`."""

    OWNER = "owner"
    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"


class ProjectScope(StrEnum):
    """Only applies to developers and viewers; owners and admins always reach every project."""

    ALL = "all"
    SELECTED = "selected"


class Organization(msgspec.Struct):
    id: OrgId
    name: str
    slug: str
    personal: bool
    created_at: datetime


class OrgMember(msgspec.Struct):
    org_id: OrgId
    user_id: uuid.UUID
    role: OrgRole
    scope: ProjectScope
    created_at: datetime
    production_console: bool = False

    def reaches_every_project(self) -> bool:
        return self.role in (OrgRole.OWNER, OrgRole.ADMIN) or self.scope is ProjectScope.ALL


class OrgAccess(msgspec.Struct):
    org: Organization
    user_id: uuid.UUID
    role: OrgRole

    @property
    def org_id(self) -> OrgId:
        return self.org.id

    RANKED: ClassVar[tuple[OrgRole, ...]] = (
        OrgRole.VIEWER,
        OrgRole.DEVELOPER,
        OrgRole.ADMIN,
        OrgRole.OWNER,
    )

    def allows(self, minimum: OrgRole) -> bool:
        return self.RANKED.index(self.role) >= self.RANKED.index(minimum)


class InvitationStatus(StrEnum):
    """`EXPIRED` is never stored: it is a pending invitation read after its `expires_at`."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"


class Invitation(msgspec.Struct):
    """An offer to join an organization, made to an address that may or may not have an account."""

    id: uuid.UUID
    org_id: OrgId
    email: str
    role: OrgRole
    scope: ProjectScope
    project_ids: list[uuid.UUID]
    production_console: bool
    invited_by: uuid.UUID | None
    status: InvitationStatus
    created_at: datetime
    expires_at: datetime

    def state(self, now: datetime) -> InvitationStatus:
        if self.status is InvitationStatus.PENDING and self.expires_at <= now:
            return InvitationStatus.EXPIRED
        return self.status
