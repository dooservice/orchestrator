from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import ProjectAgent


class ProjectAgentModel(Model):
    """A project and the agent hosting it.

    Sizing lives only in `project_resources`; a copy here would drift from it.
    """

    project_id = fields.UUIDField(primary_key=True)
    agent: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.AgentModel", related_name="projects", on_delete=fields.RESTRICT
    )
    agent_id: uuid.UUID
    project_name = fields.CharField(max_length=255, default="")
    odoo_version = fields.CharField(max_length=32, default="")
    region = fields.CharField(max_length=100, default="")
    has_repository = fields.BooleanField(default=False)
    repo_full_name = fields.CharField(max_length=512, null=True, default=None)
    user_id = fields.UUIDField()
    locked = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    org_id = fields.UUIDField(null=True)

    class Meta(Model.Meta):
        table = "project_agents"
        indexes = (Index(fields=("agent_id",)), Index(fields=("org_id",)))

    def to_struct(self) -> ProjectAgent:
        return ProjectAgent(
            project_id=self.project_id,
            agent_id=self.agent_id,
            project_name=self.project_name,
            odoo_version=self.odoo_version,
            region=self.region,
            has_repository=self.has_repository,
            repo_full_name=self.repo_full_name,
            user_id=self.user_id,
            org_id=self.org_id,
            created_at=self.created_at,
            locked=self.locked,
        )
