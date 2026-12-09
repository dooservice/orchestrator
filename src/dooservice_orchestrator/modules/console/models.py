from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.models import Model

from .domain import ConsolePullRequest, ConsoleSession


class ConsoleSessionModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField(null=True)
    project_id = fields.UUIDField(db_index=True)
    environment_id = fields.CharField(max_length=64, db_index=True)
    agent_pk = fields.UUIDField()
    agent_id = fields.CharField(max_length=255)
    user_id = fields.UUIDField()
    tool = fields.CharField(max_length=32)
    production = fields.BooleanField(default=False)
    started_at = fields.DatetimeField(auto_now_add=True)
    ended_at = fields.DatetimeField(null=True)
    end_reason = fields.CharField(max_length=32, default="")
    exit_code = fields.IntField(null=True)
    error = fields.TextField(default="")

    class Meta(Model.Meta):
        table = "console_sessions"

    def to_struct(self) -> ConsoleSession:
        return ConsoleSession(
            id=self.id,
            org_id=self.org_id,
            project_id=self.project_id,
            environment_id=self.environment_id,
            agent_pk=self.agent_pk,
            agent_id=self.agent_id,
            user_id=self.user_id,
            tool=self.tool,
            production=self.production,
            started_at=self.started_at,
            ended_at=self.ended_at,
            end_reason=self.end_reason,
            exit_code=self.exit_code,
            error=self.error,
        )


class ConsolePullRequestModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField(null=True)
    project_id = fields.UUIDField(db_index=True)
    environment_id = fields.CharField(max_length=64)
    session_id = fields.UUIDField()
    user_id = fields.UUIDField()
    branch = fields.CharField(max_length=255, default="")
    repository = fields.CharField(max_length=255)
    url = fields.CharField(max_length=500)
    number = fields.IntField(default=0)
    updated = fields.BooleanField(default=False)
    published_at = fields.DatetimeField()

    class Meta(Model.Meta):
        table = "console_pull_requests"
        unique_together = (("project_id", "environment_id", "url"),)

    def to_struct(self) -> ConsolePullRequest:
        return ConsolePullRequest(
            id=self.id,
            org_id=self.org_id,
            project_id=self.project_id,
            environment_id=self.environment_id,
            session_id=self.session_id,
            user_id=self.user_id,
            branch=self.branch,
            repository=self.repository,
            url=self.url,
            number=self.number,
            updated=self.updated,
            published_at=self.published_at,
        )
