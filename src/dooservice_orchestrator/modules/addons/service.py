"""Submodules of an environment.

Every change is a commit in the project's repository through GitHub's API, followed by a
synchronization: the list shown is what that synchronization finds on disk, never what was intended.
"""

from __future__ import annotations

import contextlib

from dooservice_git import Repo
from dooservice_transport.errors import AgentError
import httpx

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.api import EnvironmentOwnership
from dooservice_orchestrator.modules.github.api import NoAccountHere, RepoAdmin
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .candidates import RepositoryCandidates
from .domain import Branches, OnGitHub, ProjectRepo, ReadWith, Submodule, SubmoduleId, SubmoduleView
from .drift import GitHubDrift
from .errors import (
    DeployKeyMissingError,
    NewRepositoryNeedsAdminError,
    NoGitHubAccountError,
    NoMainRepositoryError,
    RepositoryNotVisibleError,
    SubmoduleAlreadyHereError,
    SubmoduleIsTheProjectError,
    SubmoduleNotDeclaredError,
    UnreadableAddressError,
)
from .key_resync import KeyResync, KeysResynced
from .reading import CodeReading
from .repository import ProjectRepoRepository, SubmoduleRepository


class SubmoduleService:
    def __init__(
        self,
        transport: JobTransport,
        submodules: SubmoduleRepository,
        repos: ProjectRepoRepository,
        github: RepoAdmin,
        dispatcher: JobDispatcher,
    ) -> None:
        self.transport = transport
        self.submodules = submodules
        self.repos = repos
        self.github = github
        self.dispatcher = dispatcher
        self.reading = CodeReading(transport, github, repos)
        self.candidates = RepositoryCandidates(github)

    @staticmethod
    def named(url: str) -> Repo:
        repo = Repo.of(url)
        if repo is None:
            raise UnreadableAddressError(url)
        return repo

    async def mine(self, access: ProjectAccess, environment_id: str) -> None:
        await EnvironmentOwnership.check(access, environment_id, self.transport)

    async def listed(self, access: ProjectAccess, environment_id: str) -> list[SubmoduleView]:
        await self.mine(access, environment_id)
        held = await self.submodules.of_environment(environment_id)
        drift = await GitHubDrift.read(self.github, access, environment_id, held)
        return await self.viewed(access, [*held, *drift.added(access.project_id, environment_id)], drift)

    async def viewed(self, access: ProjectAccess, held: list[Submodule], drift: GitHubDrift) -> list[SubmoduleView]:
        known = await self.repos.of_project(access.project_id)
        on_disk = {one.id for one in drift.held}
        views = []
        for submodule in held:
            repo = known.get(submodule.repo.https if submodule.repo else "")
            read_with = repo.read_with if repo else ReadWith.PROJECT_KEY
            keyed = read_with is ReadWith.DEPLOY_KEY and repo is not None
            views.append(
                SubmoduleView(
                    submodule=submodule,
                    private=repo.private if repo else None,
                    read_with=read_with,
                    public_key=repo.public_key if keyed and repo else "",
                    key_title=self.github.key_title(access) if keyed else "",
                    key_installed=bool(keyed and repo and repo.authorized_at),
                    on_github=drift.on_github(submodule) if submodule.id in on_disk else OnGitHub.ADDED,
                )
            )
        return views

    async def branches(self, access: ProjectAccess, url: str) -> Branches:
        """Asked of GitHub's API first; a repository the account cannot see (a fork of Odoo
        Enterprise) is asked of the server with the key a checkout would use.

        A key not yet known to be installed is proven by the server reading with it.
        Nothing is installed here: looking at a repository is not deciding to add it.
        """
        repo = self.named(url)
        await self.ensure_reachable(access, repo)
        known = await self.keyed(access, repo)
        key = (
            {
                "public_key": known.public_key,
                "key_title": self.github.key_title(access),
                "key_installed": bool(known.authorized_at),
            }
            if known
            else {}
        )
        if known is not None and known.authorized_at and not await self.still_installed(access, repo, known):
            await self.repos.gone(access.project_id, repo)
            known = await self.repos.find(access.project_id, repo) or known
            key["key_installed"] = False
        pending = known is not None and not known.authorized_at
        with contextlib.suppress(httpx.HTTPError):
            branches, head = await self.github.branches_of(access, repo)
            if branches and not pending:
                return Branches(branches=branches, head=head, **key)
            if branches:
                checked = await self.from_server(access, repo, known)
                if checked.get("readable") or checked.get("branches"):
                    await self.repos.authorized(access.project_id, repo)
                    key["key_installed"] = True
                return Branches(branches=branches, head=head, **key)
        answer = await self.from_server(access, repo, known)
        if answer.get("branches"):
            if known is not None and not known.authorized_at:
                await self.repos.authorized(access.project_id, repo)
                key["key_installed"] = True
            return Branches(branches=sorted(answer["branches"]), head=answer.get("head", ""), **key)
        return Branches(detail=answer.get("detail", ""), failure_code=answer.get("failure_code", ""), **key)

    async def still_installed(self, access: ProjectAccess, repo: Repo, known: ProjectRepo) -> bool:
        """Asked of GitHub rather than remembered, since the key may have been removed;
        when GitHub will not say, the last answer stands.
        """
        token = await self.github.token(access)
        if not token or self.github.client is None:
            return True
        try:
            return bool(await self.github.client.find_deploy_key(token, repo.path, known.public_key))
        except httpx.HTTPError:
            return True

    async def resync_keys(self, access: ProjectAccess) -> KeysResynced:
        return await KeyResync(self.transport, self.github, self.repos).resync(access)

    async def install_repo_key(self, access: ProjectAccess, url: str) -> Branches:
        repo = self.named(url)
        await self.ensure_reachable(access, repo)
        known = await self.reading.key_for(access, repo)
        return Branches(
            public_key=known.public_key if known else "",
            key_title=self.github.key_title(access),
            key_installed=bool(known and known.authorized_at),
        )

    async def keyed(self, access: ProjectAccess, repo: Repo) -> ProjectRepo | None:
        """Its key when read with a key of its own: generated on the server, not installed."""
        token = await self.github.token(access)
        if not token or await self.is_the_project(access, repo):
            return None
        known = await self.reading.known(access, token, repo)
        if known.read_with is ReadWith.DEPLOY_KEY and not known.public_key:
            with contextlib.suppress(AgentError):
                known = await self.reading.made_key(access, repo) or known
        return known if known.read_with is ReadWith.DEPLOY_KEY else None

    async def ensure_reachable(self, access: ProjectAccess, repo: Repo) -> None:
        """The connected account is never a way for a developer to read the owner's other
        repositories: only known ones, the project's own, or callers who may bring new ones in pass.
        """
        if await self.repos.find(access.project_id, repo) is not None or await self.is_the_project(access, repo):
            return
        if not await self.github.may_bring_new(access):
            raise NewRepositoryNeedsAdminError(repo.https)

    async def is_the_project(self, access: ProjectAccess, repo: Repo) -> bool:
        """The project's own repository is read with the project's key and is never a submodule of itself."""
        link = await self.github.links.find(access.project_id)
        return link is not None and Repo.of(f"https://github.com/{link.repo_full_name}") == repo

    async def from_server(self, access: ProjectAccess, repo: Repo, known: ProjectRepo | None) -> dict:
        reading = {"sealed_token": "", "token_repos": []}
        if known is None and await self.github.token(access):
            held = await self.repos.find(access.project_id, repo)
            if held is not None and held.read_with is ReadWith.TOKEN:
                reading = {"sealed_token": await self.github.sealed(access, [repo.https]), "token_repos": [repo.https]}
        try:
            return await self.transport.request_agent(
                access.agent_id,
                str(JobKind.REPO_BRANCHES),
                {"project_name": access.mapping.project_name, "url": repo.ssh, **reading},
                timeout=60,
            )
        except AgentError as error:
            return {"detail": str(error), "failure_code": error.code}

    async def tip_of(self, access: ProjectAccess, repo: Repo, branch: str) -> str:
        token = await self.github.token(access)
        if token and self.github.client is not None:
            with contextlib.suppress(httpx.HTTPError):
                return await self.github.client.get_branch_sha(token, repo.path, branch)
        answer = await self.from_server(access, repo, await self.keyed(access, repo))
        tip = (answer.get("commits") or {}).get(branch, "")
        if not tip:
            raise RepositoryNotVisibleError(repo.https, answer.get("detail") or f"no branch {branch} it can read")
        return tip

    async def add(self, access: ProjectAccess, environment_id: str, url: str, branch: str, path: str) -> str:
        """Its key, when it takes one, is installed before the commit so the synchronization
        that follows can already read it.
        """
        if not access.mapping.has_repository:
            raise NoMainRepositoryError(access.mapping.project_name)
        repo = self.named(url)
        token = await self.github.token(access)
        if not token:
            raise NoGitHubAccountError(repo.https)
        if await self.is_the_project(access, repo):
            raise SubmoduleIsTheProjectError(repo.https)
        await self.ensure_reachable(access, repo)
        where = path.strip().strip("/") or repo.path
        declared = await self.github.declared(access, environment_id) or []
        if any(one.path == where or one.repo == repo for one in declared):
            raise SubmoduleAlreadyHereError(where)

        known = await self.reading.known(access, token, repo)
        if known.read_with is ReadWith.DEPLOY_KEY and not known.authorized_at:
            raise DeployKeyMissingError(repo.https)
        tip = await self.tip_of(access, repo, branch)
        try:
            await self.github.declare(access, environment_id, repo, branch, where, repo.ssh, tip)
        except NoAccountHere as error:
            raise NoGitHubAccountError(repo.https) from error
        except httpx.HTTPStatusError as error:
            if error.response.status_code == httpx.codes.NOT_FOUND:
                raise SubmoduleNotDeclaredError(
                    repo.ssh, f"GitHub does not show {repo.path} or its branch {branch} to the connected account"
                ) from error
            raise SubmoduleNotDeclaredError(repo.ssh, str(error)) from error
        except httpx.HTTPError as error:
            raise SubmoduleNotDeclaredError(repo.ssh, str(error)) from error
        return await self.sync(access, environment_id, only=repo, fetch_repository=True)

    async def remove(self, access: ProjectAccess, environment_id: str, submodule_id: SubmoduleId) -> str:
        """Its key stays: another branch may still declare the same repository, and a read-only
        key is harmless. Keys go with the project.
        """
        await self.mine(access, environment_id)
        held = await self.submodules.get(environment_id, submodule_id)
        if held.repo is None:
            raise UnreadableAddressError(held.path)
        try:
            where = await self.github.undeclare(access, environment_id, held.repo)
        except NoAccountHere as error:
            raise NoGitHubAccountError(held.repo.https) from error
        except httpx.HTTPError as error:
            raise SubmoduleNotDeclaredError(held.repo.ssh, str(error)) from error
        if not where:
            raise SubmoduleNotDeclaredError(held.repo.ssh, "this branch does not declare it")
        return await self.sync(access, environment_id, fetch_repository=True)

    async def install_key(self, access: ProjectAccess, environment_id: str, submodule_id: SubmoduleId) -> None:
        await self.mine(access, environment_id)
        held = await self.submodules.get(environment_id, submodule_id)
        if held.repo is None:
            raise UnreadableAddressError(held.path)
        await self.reading.key_for(access, held.repo)

    async def sync(
        self,
        access: ProjectAccess,
        environment_id: str,
        only: Repo | None = None,
        fetch_repository: bool = True,
    ) -> str:
        """The project's repository is fetched first: it declares the submodules, and a stale copy
        lists ones its branch no longer has. Sent as a job because a checkout takes minutes.
        """
        await self.mine(access, environment_id)
        branch = await self.github.branch_for(access, environment_id)
        job_id = await self.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.SUBMODULE_SYNC),
            {
                "environment_id": environment_id,
                "only_url": only.ssh if only else "",
                "fetch_repository": fetch_repository,
                **await self.reading.for_branch(access, branch),
            },
            user_id=access.user_id,
            environment_id=environment_id,
        )
        return str(job_id)
