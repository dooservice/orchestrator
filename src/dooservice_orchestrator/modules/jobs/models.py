from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from dooservice_protocol import JobState

from .domain import Job


class JobModel(Model):
    """`stage` and `pct` are kept so a screen opened later can still follow the job. `commit`
    keeps a push of the same commit from deploying it again."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    agent: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.AgentModel", related_name="jobs", on_delete=fields.RESTRICT
    )
    agent_id: uuid.UUID
    user_id = fields.UUIDField(null=True)
    kind = fields.CharField(max_length=100)
    environment_id = fields.CharField(max_length=64, default="", db_default="")
    status = fields.CharField(max_length=20, default=str(JobState.QUEUED))
    error = fields.TextField(null=True)
    error_code = fields.CharField(max_length=64, default="", db_default="")
    error_params = fields.JSONField(default=dict, db_default="{}")
    created_at = fields.DatetimeField(auto_now_add=True)
    completed_at = fields.DatetimeField(null=True)
    stage = fields.CharField(max_length=255, default="", db_default="")
    pct = fields.IntField(default=0, db_default=0)
    commit = fields.CharField(max_length=64, default="", db_default="")

    class Meta(Model.Meta):
        table = "jobs"
        indexes = (
            Index(fields=("agent_id", "status", "created_at")),
            Index(fields=("user_id", "created_at")),
            Index(fields=("environment_id", "kind")),
        )

    def to_struct(self) -> Job:
        return Job(
            id=self.id,
            agent_id=self.agent_id,
            user_id=self.user_id,
            kind=self.kind,
            environment_id=self.environment_id,
            status=JobState(self.status),
            error=self.error,
            created_at=self.created_at,
            completed_at=self.completed_at,
            stage=self.stage,
            pct=self.pct,
            error_code=self.error_code,
            error_params=self.error_params or {},
        )
