from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import Invitation, InvitationStatus, OrgRole, ProjectScope


class OrgInvitationModel(Model):
    """Only the token's SHA-256 is kept, so a copy of the table opens no organization."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField()
    email = fields.CharField(max_length=254)
    role = fields.CharField(max_length=32)
    scope = fields.CharField(max_length=16, default=str(ProjectScope.ALL))
    project_ids = fields.JSONField(default=list)
    production_console = fields.BooleanField(default=False)
    token_hash = fields.CharField(max_length=64, unique=True)
    invited_by = fields.UUIDField(null=True)
    status = fields.CharField(max_length=16, default=str(InvitationStatus.PENDING))
    accepted_by = fields.UUIDField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField()
    finished_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "org_invitations"
        indexes = (Index(fields=("org_id", "status")),)

    def to_struct(self) -> Invitation:
        return Invitation(
            id=self.id,
            org_id=self.org_id,
            email=self.email,
            role=OrgRole(self.role),
            scope=ProjectScope(self.scope),
            project_ids=[uuid.UUID(str(project_id)) for project_id in self.project_ids],
            production_console=self.production_console,
            invited_by=self.invited_by,
            status=InvitationStatus(self.status),
            created_at=self.created_at,
            expires_at=self.expires_at,
        )
