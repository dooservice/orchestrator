from __future__ import annotations

import logging

from dooservice_git import GitModules, Repo, Submodule
from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI
import httpx

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.access.domain import ProjectRole
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .app_tokens import GitHubAppTokens
from .client import GitHubApiClient
from .config import GitHubConfig
from .repository import GitHubLinkRepository, GitHubTokenRepository
from .sealed import Sealed

log = logging.getLogger(__name__)


class RepoAdmin:
    def __init__(
        self,
        client: GitHubApiClient | None,
        links: GitHubLinkRepository,
        tokens: GitHubTokenRepository,
        app: GitHubAppTokens | None = None,
    ) -> None:
        self.client = client
        self.links = links
        self.tokens = tokens
        self.app = app

    @classmethod
    def of(cls, app: FastAPI, config: Config) -> RepoAdmin:
        github = config.section(GitHubConfig)
        return cls(
            GitHubApiClient(github.client_id, github.client_secret),
            GitHubLinkRepository(),
            GitHubTokenRepository(Ports.of(app).get(TokenCipher)),
            GitHubAppTokens(github),
        )

    async def token(self, access: ProjectAccess) -> str:
        link = await self.links.find(access.project_id)
        token = await self.tokens.find(link.owner_user_id) if link else None
        return token.access_token if token else ""

    async def may_bring_new(self, access: ProjectAccess) -> bool:
        """Only whoever connected the account, or a project admin, may reach repositories new to the project."""
        if access.membership.role is ProjectRole.ADMIN:
            return True
        link = await self.links.find(access.project_id)
        return link is not None and link.owner_user_id == access.user_id

    async def sealed(self, access: ProjectAccess, repos: list[str]) -> str:
        """What the server reads `repos` with, sealed with the key it publishes in its heartbeat: a
        token for just those when the GitHub App is installed on them, else the account's.
        An agent without a key gets an empty string."""
        named = [repo for url in repos if (repo := Repo.of(url)) is not None]
        narrow = await self.app.reading(named) if self.app is not None and len(named) == len(repos) else ""
        token = narrow or await self.token(access)
        agent = access.agent
        return Sealed.of(token, agent.sealing_key) if token and agent.sealing_key else ""

    async def branch_for(self, access: ProjectAccess, environment_id: str) -> str:
        """Submodules are declared per branch: production may carry one that staging does not."""
        link = await self.links.find(access.project_id)
        if link is None:
            return ""
        return (link.env_branch_map or {}).get(environment_id, "") or link.default_branch

    async def declared(self, access: ProjectAccess, environment_id: str) -> list[Submodule] | None:
        return await self.declared_on(access, await self.branch_for(access, environment_id))

    async def declared_on(self, access: ProjectAccess, branch: str) -> list[Submodule] | None:
        """None, not an empty list, when `.gitmodules` could not be read: no submodules and no answer differ."""
        link = await self.links.find(access.project_id)
        token = await self.token(access)
        if link is None or not token or self.client is None:
            return None
        try:
            content = await self.client.read_gitmodules(token, link.repo_full_name, branch)
        except httpx.HTTPError:
            log.info("could not read the .gitmodules of %s on %s", link.repo_full_name, branch)
            return None
        return [one for one in GitModules.read(content) if one.repo]

    async def branches_of(self, access: ProjectAccess, repo: Repo) -> tuple[list[str], str]:
        token = await self.token(access)
        if not token or self.client is None:
            return [], ""
        repository = await self.client.get_json(token, f"/repos/{repo.path}")
        return sorted(await self.client.list_branches(token, repo.path)), repository.get("default_branch", "")

    async def declare(
        self,
        access: ProjectAccess,
        environment_id: str,
        repo: Repo,
        branch: str,
        path: str,
        address: str = "",
        sha: str = "",
    ) -> None:
        """Declare the submodule in the project's repository through GitHub.

        `address` is the URL `.gitmodules` records, SSH by default. `sha` is the gitlink
        target when it was read elsewhere than from GitHub's API, such as from the server
        for a repository the API does not show.
        """
        link = await self.links.find(access.project_id)
        token = await self.token(access)
        if link is None or not token or self.client is None:
            raise NoAccountHere
        into = await self.branch_for(access, environment_id)
        sha = sha or await self.client.get_branch_sha(token, repo.path, branch)
        content = await self.client.read_gitmodules(token, link.repo_full_name, into)
        await self.client.declare_submodule(
            token,
            link.repo_full_name,
            into,
            path,
            address or repo.ssh,
            sha,
            GitModules.declaring(content, Submodule(path=path, url=address or repo.ssh, branch=branch)),
        )

    async def undeclare(self, access: ProjectAccess, environment_id: str, repo: Repo) -> str:
        """Returns the path the submodule had, or an empty string when it was not declared."""
        link = await self.links.find(access.project_id)
        token = await self.token(access)
        if link is None or not token or self.client is None:
            raise NoAccountHere
        into = await self.branch_for(access, environment_id)
        content = await self.client.read_gitmodules(token, link.repo_full_name, into)
        declared = GitModules.find(content, repo)
        if declared is None:
            return ""
        await self.client.undeclare_submodule(
            token, link.repo_full_name, into, declared.path, GitModules.without(content, declared.path)
        )
        return declared.path

    async def point(self, access: ProjectAccess, environment_id: str, moves: dict[str, str], message: str) -> str:
        link = await self.links.find(access.project_id)
        token = await self.token(access)
        if link is None or not token or self.client is None:
            raise NoAccountHere
        into = await self.branch_for(access, environment_id)
        return await self.client.point_submodules(token, link.repo_full_name, into, moves, message)

    async def pinned(self, access: ProjectAccess, environment_id: str, paths: list[str]) -> tuple[str, dict[str, str]]:
        """The branch head, and the commit it pins each path at."""
        link = await self.links.find(access.project_id)
        token = await self.token(access)
        if link is None or not token or self.client is None:
            raise NoAccountHere
        branch = await self.branch_for(access, environment_id)
        head = await self.client.get_branch_sha(token, link.repo_full_name, branch)
        return head, {path: await self.client.gitlink(token, link.repo_full_name, head, path) for path in paths}

    async def install_key(self, access: ProjectAccess, repo: Repo, public_key: str) -> int | None:
        """Its id when GitHub took it, 0 when already installed, None when it could not be installed."""
        token = await self.token(access)
        if not token or not public_key or self.client is None:
            return None
        try:
            return await self.client.add_deploy_key(token, repo.path, self.key_title(access), public_key)
        except httpx.HTTPStatusError as error:
            if error.response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
                return 0
            log.info("the key for %s could not be installed: %s", repo.https, error)
            return None
        except httpx.HTTPError as error:
            log.info("the key for %s could not be installed: %s", repo.https, error)
            return None

    async def key_id(self, access: ProjectAccess, repo: Repo, installed: int, public_key: str) -> int:
        """The id of a key `install_key` took, or found it already there under."""
        token = await self.token(access)
        if installed or not token or self.client is None:
            return installed
        try:
            return await self.client.find_deploy_key(token, repo.path, public_key)
        except httpx.HTTPError as error:
            log.info("could not ask GitHub about the key of %s: %s", repo.https, error)
            return 0

    async def install_project_key(self, access: ProjectAccess, public_key: str) -> int:
        """Its id on the project's repository, or 0 when it is not there."""
        link = await self.links.find(access.project_id)
        repo = Repo.of(f"https://github.com/{link.repo_full_name}") if link else None
        if repo is None:
            return 0
        installed = await self.install_key(access, repo, public_key)
        return 0 if installed is None else await self.key_id(access, repo, installed, public_key)

    async def remove_key(self, access: ProjectAccess, repo: Repo, key_id: int, public_key: str) -> None:
        """A key pasted by hand has no stored id, so it is found by its material."""
        token = await self.token(access)
        if not token or self.client is None:
            return
        try:
            found = key_id or await self.client.find_deploy_key(token, repo.path, public_key)
            if found:
                await self.client.delete_deploy_key(token, repo.path, found)
        except httpx.HTTPError as error:
            log.info("the key for %s could not be removed: %s", repo.https, error)

    @staticmethod
    def key_title(access: ProjectAccess) -> str:
        return f"dooservice-{access.mapping.project_name}-deploy"


class NoAccountHere(Exception):
    """This project has no GitHub account able to write in its repository."""
