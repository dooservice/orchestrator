from __future__ import annotations

from datetime import datetime
import uuid

import msgspec


class GitHubToken(msgspec.Struct):
    user_id: uuid.UUID
    access_token: str
    scopes: str
    github_user_id: int
    github_login: str
    avatar_url: str

    def scope_list(self) -> list[str]:
        return self.scopes.split(",") if self.scopes else []


class RepoLink(msgspec.Struct):
    project_id: uuid.UUID
    owner_user_id: uuid.UUID
    repo_full_name: str
    repo_id: int
    default_branch: str
    webhook_id: int | None
    project_deploy_key_id: int | None
    project_deploy_key_public_key: str | None
    project_deploy_key_checked_at: datetime | None
    env_branch_map: dict[str, str]
