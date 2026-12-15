from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_orchestrator.credentials.tokens import TokenCipher

from .domain import GitHubToken, RepoLink
from .models import GitHubOAuthTokenModel, ProjectGitHubModel


class GitHubTokenRepository:
    """The only place a stored GitHub token is encrypted or decrypted, so no caller can forget to."""

    def __init__(self, cipher: TokenCipher | None = None) -> None:
        self.cipher = cipher

    async def save(
        self,
        user_id: uuid.UUID,
        access_token: str,
        scopes: str,
        github_user_id: int,
        github_login: str,
        avatar_url: str,
    ) -> GitHubToken:
        result = await GitHubOAuthTokenModel.update_or_create(
            user_id=user_id,
            defaults={
                "access_token": self.sealed(access_token),
                "scopes": scopes,
                "github_user_id": github_user_id,
                "github_login": github_login,
                "avatar_url": avatar_url,
            },
        )
        return self.opened(result[0].to_struct())

    async def find(self, user_id: uuid.UUID) -> GitHubToken | None:
        model = await GitHubOAuthTokenModel.filter(user_id=user_id).first()
        return self.opened(model.to_struct()) if model else None

    async def delete(self, user_id: uuid.UUID) -> None:
        await GitHubOAuthTokenModel.filter(user_id=user_id).delete()

    def sealed(self, access_token: str) -> str:
        return self.cipher.encrypt(access_token) if self.cipher else access_token

    def opened(self, token: GitHubToken) -> GitHubToken:
        """Without a cipher, as when the module boots alone, the stored value is returned unchanged."""
        if self.cipher is None:
            return token
        token.access_token = self.cipher.decrypt(token.access_token)
        return token


class GitHubLinkRepository:
    async def save(
        self,
        project_id: uuid.UUID,
        owner_user_id: uuid.UUID,
        repo_full_name: str,
        repo_id: int,
        default_branch: str,
        webhook_id: int | None,
    ) -> RepoLink:
        result = await ProjectGitHubModel.update_or_create(
            project_id=project_id,
            defaults={
                "owner_user_id": owner_user_id,
                "repo_full_name": repo_full_name,
                "repo_id": repo_id,
                "default_branch": default_branch,
                "webhook_id": webhook_id,
            },
        )
        return result[0].to_struct()

    async def find(self, project_id: uuid.UUID) -> RepoLink | None:
        model = await ProjectGitHubModel.get_or_none(project_id=project_id)
        return model.to_struct() if model else None

    async def find_by_repo_full_name(self, repo_full_name: str) -> RepoLink | None:
        model = await ProjectGitHubModel.get_or_none(repo_full_name=repo_full_name)
        return model.to_struct() if model else None

    async def project_with_environment(self, environment_id: str) -> uuid.UUID | None:
        """The project whose branch map names the environment: one too new to have reported yet."""
        for link in await ProjectGitHubModel.all():
            if environment_id in (link.env_branch_map or {}):
                return link.project_id
        return None

    async def delete(self, project_id: uuid.UUID) -> None:
        await ProjectGitHubModel.filter(project_id=project_id).delete()

    async def save_deploy_key(
        self, project_id: uuid.UUID, key_id: int, public_key: str, checked: bool = False
    ) -> datetime | None:
        """One check holds for the whole project: a deploy key belongs to the repository and all its
        branches. Returns when it was checked, if it was."""
        checked_at = datetime.now(UTC) if checked else None
        changes: dict = {"project_deploy_key_id": key_id, "project_deploy_key_public_key": public_key}
        if checked_at is not None:
            changes["project_deploy_key_checked_at"] = checked_at
        await ProjectGitHubModel.filter(project_id=project_id).update(**changes)
        return checked_at

    async def save_env_branch(self, project_id: uuid.UUID, environment_id: uuid.UUID, branch: str) -> None:
        model = await ProjectGitHubModel.get_or_none(project_id=project_id)
        if model is None:
            return
        branch_map = dict(model.env_branch_map or {})
        branch_map[str(environment_id)] = branch
        await ProjectGitHubModel.filter(project_id=project_id).update(env_branch_map=branch_map)

    async def environments_for_branch(self, project_id: uuid.UUID, branch: str) -> list[str]:
        link = await self.find(project_id)
        if link is None:
            return []
        return [env_id for env_id, mapped in link.env_branch_map.items() if mapped == branch]

    async def forget_environment(self, project_id: uuid.UUID, environment_id: str) -> None:
        link = await self.find(project_id)
        if link is None:
            return
        link.env_branch_map.pop(environment_id, None)
        await ProjectGitHubModel.filter(project_id=project_id).update(env_branch_map=link.env_branch_map)
