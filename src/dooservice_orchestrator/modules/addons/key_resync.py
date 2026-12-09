"""Bringing a project's keys back in step between its server and GitHub.

A key whose private half was lost on the server still looks installed here and on GitHub, so
every deploy fails while nothing offers to reinstall it. Asking the server regenerates missing
keys; each is then installed whether or not the record says so, since it may have been removed
on GitHub. A changed key replaces the old one, and any other key of ours is removed.
"""

from __future__ import annotations

from dooservice_git import Repo
import msgspec

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.github.api import RepoAdmin
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .constants import KEY_SETUP_TIMEOUT_SECONDS
from .orphan_keys import OrphanKeys
from .repository import ProjectRepoRepository


class KeysResynced(msgspec.Struct):
    checked: int = 0
    renewed: list[str] = msgspec.field(default_factory=list)
    failed: list[str] = msgspec.field(default_factory=list)
    pruned: int = 0


class KeyResync:
    def __init__(self, transport: JobTransport, github: RepoAdmin, repos: ProjectRepoRepository) -> None:
        self.transport = transport
        self.github = github
        self.repos = repos
        self.orphans = OrphanKeys(github)

    async def resync(self, access: ProjectAccess) -> KeysResynced:
        result = KeysResynced()
        await self.project_key(access, result)
        for held in (await self.repos.of_project(access.project_id)).values():
            if held.repo is not None and held.public_key:
                await self.repo_key(access, held.repo, held.public_key, held.deploy_key_id, result)
        return result

    async def project_key(self, access: ProjectAccess, result: KeysResynced) -> None:
        link = await self.github.links.find(access.project_id)
        main = Repo.of(f"https://github.com/{link.repo_full_name}") if link else None
        if link is None or main is None:
            return
        public_key = await self.ask(access, JobKind.PROJECT_KEY_SETUP, {})
        kept = link.project_deploy_key_public_key or ""
        result.checked += 1
        installed = await self.github.install_key(access, main, public_key)
        if installed is None:
            result.failed.append(main.path)
            return
        if public_key != kept:
            await self.github.remove_key(access, main, link.project_deploy_key_id or 0, kept)
        if installed or public_key != kept:
            await self.github.links.save_deploy_key(
                access.project_id, await self.key_id(access, main, installed, public_key), public_key, checked=True
            )
            result.renewed.append(main.path)
        result.pruned += await self.orphans.prune(access, main, public_key, main=True)

    async def repo_key(self, access: ProjectAccess, repo: Repo, kept: str, key_id: int, result: KeysResynced) -> None:
        public_key = await self.ask(access, JobKind.SUBMODULE_KEY_SETUP, {"repo_url": repo.ssh})
        result.checked += 1
        installed = await self.github.install_key(access, repo, public_key)
        if installed is None:
            result.failed.append(repo.path)
            await self.repos.keyed(access.project_id, repo, public_key, None)
            return
        if public_key != kept:
            await self.github.remove_key(access, repo, key_id, kept)
        if installed or public_key != kept:
            await self.repos.keyed(
                access.project_id, repo, public_key, await self.key_id(access, repo, installed, public_key)
            )
            result.renewed.append(repo.path)
        result.pruned += await self.orphans.prune(access, repo, public_key, main=False)

    async def key_id(self, access: ProjectAccess, repo: Repo, installed: int, public_key: str) -> int:
        token = await self.github.token(access)
        if installed or not token or self.github.client is None:
            return installed
        return await self.github.client.find_deploy_key(token, repo.path, public_key)

    async def ask(self, access: ProjectAccess, kind: JobKind, args: dict) -> str:
        reply = await self.transport.request_agent(
            access.agent_id,
            str(kind),
            {"project_name": access.mapping.project_name, **args},
            timeout=KEY_SETUP_TIMEOUT_SECONDS,
        )
        return str(reply.get("public_key", ""))
