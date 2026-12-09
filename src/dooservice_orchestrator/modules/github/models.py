from __future__ import annotations

from typing import ClassVar
import uuid

from tortoise import fields
from tortoise.models import Model

from .domain import GitHubToken, RepoLink


class GitHubOAuthTokenModel(Model):
    sealed_columns: ClassVar[tuple[str, ...]] = ("access_token",)

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.UserModel", related_name="github_oauth_tokens", on_delete=fields.CASCADE
    )
    user_id: uuid.UUID
    access_token = fields.CharField(max_length=512)
    scopes = fields.CharField(max_length=512, default="")
    github_user_id = fields.IntField()
    github_login = fields.CharField(max_length=255)
    avatar_url = fields.CharField(max_length=512, default="")
    granted_at = fields.DatetimeField(auto_now=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "github_oauth_tokens"
        unique_together = (("user",),)

    def to_struct(self) -> GitHubToken:
        return GitHubToken(
            user_id=self.user_id,
            access_token=self.access_token,
            scopes=self.scopes,
            github_user_id=self.github_user_id,
            github_login=self.github_login,
            avatar_url=self.avatar_url,
        )


class ProjectGitHubModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    project_id = fields.UUIDField(unique=True)
    owner_user_id = fields.UUIDField()
    repo_full_name = fields.CharField(max_length=512)
    repo_id = fields.IntField()
    default_branch = fields.CharField(max_length=255, default="main")
    webhook_id = fields.IntField(null=True)
    project_deploy_key_id = fields.IntField(null=True)
    project_deploy_key_public_key = fields.CharField(max_length=1024, null=True)
    project_deploy_key_checked_at = fields.DatetimeField(null=True)
    env_branch_map = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "project_github"

    def to_struct(self) -> RepoLink:
        return RepoLink(
            project_id=self.project_id,
            owner_user_id=self.owner_user_id,
            repo_full_name=self.repo_full_name,
            repo_id=self.repo_id,
            default_branch=self.default_branch,
            webhook_id=self.webhook_id,
            project_deploy_key_id=self.project_deploy_key_id,
            project_deploy_key_public_key=self.project_deploy_key_public_key,
            project_deploy_key_checked_at=self.project_deploy_key_checked_at,
            env_branch_map=dict(self.env_branch_map or {}),
        )


class GitHubCommitModel(Model):
    """A commit as GitHub first described it, so a deployment keeps it whatever happens to the repository later."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    repo_full_name = fields.CharField(max_length=512)
    sha = fields.CharField(max_length=64)
    message = fields.TextField(default="")
    author_name = fields.CharField(max_length=255, default="")
    author_login = fields.CharField(max_length=255, default="")
    avatar_url = fields.CharField(max_length=512, default="")
    url = fields.CharField(max_length=1024, default="")
    committed_at = fields.CharField(max_length=40, default="")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "github_commits"
        unique_together = (("repo_full_name", "sha"),)


class GitHubCommitRangeModel(Model):
    """The commits a deployment brought from base to head, oldest first."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    repo_full_name = fields.CharField(max_length=512)
    base = fields.CharField(max_length=64)
    head = fields.CharField(max_length=64)
    shas = fields.JSONField(default=list)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "github_commit_ranges"
        unique_together = (("repo_full_name", "base", "head"),)
