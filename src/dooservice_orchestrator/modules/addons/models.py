from __future__ import annotations

import uuid

from dooservice_git import Repo
from tortoise import fields
from tortoise.models import Model

from .domain import ProjectRepo, Submodule, SubmoduleState


class SubmoduleModel(Model):
    """Replaced as a whole with each report from the agent.

    `commit_sha` because `commit` is a reserved word in SQL and breaks every insert.
    """

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    project_id = fields.UUIDField(db_index=True)
    environment_id = fields.CharField(max_length=64, db_index=True)
    repo_url = fields.CharField(max_length=512)
    path = fields.CharField(max_length=255)
    branch = fields.CharField(max_length=255, default="")
    commit_sha = fields.CharField(max_length=64, default="")
    state = fields.CharField(max_length=16, default=SubmoduleState.MISSING)
    synced_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "environment_submodules"
        unique_together = (("environment_id", "path"),)

    def to_struct(self) -> Submodule:
        return Submodule(
            id=self.id,
            project_id=self.project_id,
            environment_id=self.environment_id,
            repo=Repo.of(self.repo_url),
            path=self.path,
            branch=self.branch,
            commit=self.commit_sha,
            state=SubmoduleState(self.state),
            synced_at=self.synced_at,
        )


class RepoKeyModel(Model):
    """One row per repository, not per environment: GitHub does not let one key be installed on
    two repositories. `private` stays null until GitHub has been asked.
    """

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    project_id = fields.UUIDField(db_index=True)
    repo_url = fields.CharField(max_length=512)
    public_key = fields.TextField(default="")
    deploy_key_id = fields.IntField(default=0)
    authorized_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    private = fields.BooleanField(null=True)
    admin = fields.BooleanField(default=False, db_default=False)
    checked_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "project_repo_keys"
        unique_together = (("project_id", "repo_url"),)

    def to_struct(self) -> ProjectRepo:
        return ProjectRepo(
            project_id=self.project_id,
            repo=Repo.of(self.repo_url),
            private=self.private,
            admin=self.admin,
            checked_at=self.checked_at,
            public_key=self.public_key,
            deploy_key_id=self.deploy_key_id,
            authorized_at=self.authorized_at,
        )
