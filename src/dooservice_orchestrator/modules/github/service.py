from __future__ import annotations

import logging
import uuid

from dooservice_kernel.config import Config
import httpx

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.projects.domain import GitHubLink, LinkedRepo, ProjectId, RepoCommit, VerifiedRepo

from .client import GitHubApiClient
from .commits import CommitHistory
from .config import GitHubConfig
from .constants import PROJECT_DEPLOY_KEY_TITLE
from .errors import GitHubNotConnectedError, RepoNotAccessibleError
from .pull_requests import PullRequests
from .repository import GitHubLinkRepository, GitHubTokenRepository
from .sealed import Sealed

log = logging.getLogger(__name__)


class GitHubIntegrationService:
    def __init__(
        self,
        config: Config,
        client: GitHubApiClient,
        links: GitHubLinkRepository,
        tokens: GitHubTokenRepository,
        transport: JobTransport,
    ) -> None:
        self.config = config
        self.client = client
        self.links = links
        self.tokens = tokens
        self.transport = transport
        self.history = CommitHistory(client, links, tokens)
        self.pulls = PullRequests(client, links, tokens)

    def webhook_url(self) -> str:
        return f"{self.config.server.public_url.rstrip('/')}/webhooks/github"

    def webhook_secret(self) -> str:
        return self.config.section(GitHubConfig).webhook_secret

    @property
    def fully_configured(self) -> bool:
        return self.config.section(GitHubConfig).configured and bool(self.config.section(GitHubConfig).webhook_secret)

    async def verify_repo(self, user_id: uuid.UUID, repo_full_name: str, repo_id: int) -> VerifiedRepo:
        """The person must be able to push to the repository.

        Linking one nobody here can push to would take its pushes into this project and
        break the webhook of the project that owns it.
        """
        token = await self.tokens.find(user_id)
        if token is None:
            raise GitHubNotConnectedError()
        found = await self.client.find_repo(token.access_token, repo_full_name)
        allowed = found is not None and (
            (found.get("permissions") or {}).get("push") or (found.get("permissions") or {}).get("admin")
        )
        if found is None or not allowed or (repo_id and int(found.get("id", 0)) != repo_id):
            raise RepoNotAccessibleError(repo_full_name)
        return VerifiedRepo(
            repo_full_name=str(found["full_name"]),
            repo_id=int(found["id"]),
            default_branch=str(found.get("default_branch") or ""),
        )

    async def link_repo(
        self,
        project_id: ProjectId,
        user_id: uuid.UUID,
        repo_full_name: str,
        repo_id: int,
        default_branch: str,
        public_key: str | None,
    ) -> LinkedRepo | None:
        webhook_id: int | None = None
        deploy_key_id = 0
        token = await self.tokens.find(user_id)

        if self.fully_configured and token is not None:
            try:
                webhook_id = await self.client.create_webhook(
                    token.access_token, repo_full_name, self.webhook_url(), self.webhook_secret()
                )
            except httpx.HTTPError:
                log.exception("failed to create webhook for %s", repo_full_name)
            if public_key:
                try:
                    deploy_key_id = await self.client.add_deploy_key(
                        token.access_token,
                        repo_full_name,
                        title=PROJECT_DEPLOY_KEY_TITLE,
                        public_key=public_key,
                    )
                except httpx.HTTPError:
                    log.exception("failed to create deploy key for %s", repo_full_name)

        link = await self.links.save(project_id, user_id, repo_full_name, repo_id, default_branch, webhook_id)
        if public_key:
            await self.links.save_deploy_key(project_id, deploy_key_id, public_key)
        return LinkedRepo(repo_full_name=link.repo_full_name, default_branch=link.default_branch)

    async def save_env_branch(self, project_id: ProjectId, environment_id: uuid.UUID, branch: str) -> None:
        await self.links.save_env_branch(project_id, environment_id, branch)

    async def install_project_key(self, access, public_key: str, tokens) -> int:
        """The id GitHub gives the key, or 0 without an account or admin rights on the repository.

        A deploy key cannot live on two repositories, so GitHub's 422 for an already installed
        key is an answer, not a failure: the key is then looked up.
        """
        link = await self.links.find(access.project_id)
        token = await tokens.find(link.owner_user_id) if link else None
        if link is None or token is None:
            return 0
        try:
            return await self.client.add_deploy_key(
                token.access_token,
                link.repo_full_name,
                f"dooservice-{access.mapping.project_name}-deploy",
                public_key,
            )
        except httpx.HTTPError as error:
            log.info("could not install the project key on %s: %s", link.repo_full_name, error)
            return await self.is_project_key_installed(access, public_key, tokens)

    async def is_project_key_installed(self, access, public_key: str, tokens) -> int:
        """Asked of GitHub every time: the stored state misses keys pasted or removed by hand."""
        link = await self.links.find(access.project_id)
        token = await tokens.find(link.owner_user_id) if link else None
        if link is None or token is None or not public_key:
            return 0
        try:
            return await self.client.find_deploy_key(token.access_token, link.repo_full_name, public_key)
        except httpx.HTTPError as error:
            log.info("could not ask GitHub about the key of %s: %s", link.repo_full_name, error)
            return 0

    async def cleanup_project(self, project_id: ProjectId) -> None:
        link = await self.links.find(project_id)
        if link is None:
            await self.links.delete(project_id)
            return
        token = await self.tokens.find(link.owner_user_id)
        if token is not None:
            if link.webhook_id:
                try:
                    await self.client.delete_webhook(token.access_token, link.repo_full_name, link.webhook_id)
                except httpx.HTTPError:
                    log.warning("could not delete webhook for %s", link.repo_full_name)
            if link.project_deploy_key_id:
                try:
                    await self.client.delete_deploy_key(
                        token.access_token, link.repo_full_name, link.project_deploy_key_id
                    )
                except httpx.HTTPError:
                    log.warning("could not delete deploy key for %s", link.repo_full_name)
        await self.links.delete(project_id)

    async def sealed_token(self, project_id: ProjectId, agent_pk: uuid.UUID) -> str:
        """The connecting account's token, sealed for the one agent that uses it.

        It reads the submodules no project key opens, such as forks or Enterprise. Without a
        connected account or an agent sealing key, it is an empty string.
        """
        link = await self.links.find(project_id)
        token = await self.tokens.find(link.owner_user_id) if link else None
        if token is None:
            return ""
        agent = await AgentRepository().get(agent_pk)
        return Sealed.of(token.access_token, agent.sealing_key)

    async def find_link(self, project_id: ProjectId) -> GitHubLink | None:
        link = await self.links.find(project_id)
        if link is None:
            return None
        return GitHubLink(
            repo_full_name=link.repo_full_name,
            default_branch=link.default_branch,
            env_branch_map=link.env_branch_map,
        )

    async def ensure_env_branch(self, project_id: ProjectId, branch: str, source_branch: str) -> None:
        link = await self.links.find(project_id)
        if link is None:
            return
        token = await self.tokens.find(link.owner_user_id)
        if token is None:
            return
        try:
            await self.client.create_branch_from(
                token.access_token, link.repo_full_name, new_branch=branch, source_branch=source_branch
            )
        except httpx.HTTPError:
            log.exception("failed to ensure branch %s on %s", branch, link.repo_full_name)

    async def commits(self, project_id: ProjectId, shas: list[str]) -> dict[str, RepoCommit]:
        return await self.history.of(project_id, shas)

    async def commits_between(self, project_id: ProjectId, base: str, head: str) -> list[RepoCommit] | None:
        return await self.history.between(project_id, base, head)

    async def contains(self, project_id: ProjectId, commit: str, head: str) -> bool:
        return await self.pulls.contains(project_id, commit, head)
