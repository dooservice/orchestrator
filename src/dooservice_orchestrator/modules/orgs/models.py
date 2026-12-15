from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import Organization, OrgMember, OrgRole, ProjectScope


class OrganizationModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    name = fields.CharField(max_length=255)
    slug = fields.CharField(max_length=255, unique=True)
    personal = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "organizations"

    def to_struct(self) -> Organization:
        return Organization(
            id=self.id,
            name=self.name,
            slug=self.slug,
            personal=self.personal,
            created_at=self.created_at,
        )


class OrgMemberModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField()
    user_id = fields.UUIDField()
    role = fields.CharField(max_length=32)
    scope = fields.CharField(max_length=16, default=str(ProjectScope.ALL), db_default=str(ProjectScope.ALL))
    production_console = fields.BooleanField(default=False, db_default=False)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "org_members"
        unique_together = (("org_id", "user_id"),)
        indexes = (Index(fields=("user_id",)),)

    def to_struct(self) -> OrgMember:
        return OrgMember(
            org_id=self.org_id,
            user_id=self.user_id,
            role=OrgRole(self.role),
            scope=ProjectScope(self.scope),
            created_at=self.created_at,
            production_console=self.production_console,
        )


class OrgMemberProjectModel(Model):
    """Rows exist only for members with `ProjectScope.SELECTED`; `ALL` members have none."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField()
    user_id = fields.UUIDField()
    project_id = fields.UUIDField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "org_member_projects"
        unique_together = (("org_id", "user_id", "project_id"),)
