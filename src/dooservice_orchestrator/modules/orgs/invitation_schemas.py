from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import EmailAddress
from pydantic import Field

from .domain import Invitation, InvitationStatus, OrgRole, ProjectScope


class SendInvitationRequest(Schema):
    email: EmailAddress
    role: OrgRole = OrgRole.VIEWER
    scope: ProjectScope = ProjectScope.ALL
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    production_console: bool = False


class InvitationTokenRequest(Schema):
    token: str = Field(min_length=16, max_length=128)


class InvitationResponse(Schema):
    """Says nothing of whether the address has an account."""

    id: uuid.UUID
    email: str
    role: OrgRole
    scope: ProjectScope
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    production_console: bool
    status: InvitationStatus
    invited_by_name: str = ""
    created_at: datetime
    expires_at: datetime

    @classmethod
    def of(cls, invitation: Invitation, invited_by_name: str = "") -> InvitationResponse:
        return cls(
            id=invitation.id,
            email=invitation.email,
            role=invitation.role,
            scope=invitation.scope,
            project_ids=invitation.project_ids,
            production_console=invitation.production_console,
            status=invitation.state(datetime.now(UTC)),
            invited_by_name=invited_by_name,
            created_at=invitation.created_at,
            expires_at=invitation.expires_at,
        )


class InvitationPreviewResponse(Schema):
    org_name: str
    inviter_name: str
    email: str
    role: OrgRole
    status: InvitationStatus
    expires_at: datetime
