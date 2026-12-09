"""How a job reads the repositories of one branch, decided before it is sent.

Everything a key of ours can open is read with that key; the token, sealed for the server,
reaches only the repositories listed in `token_repos`.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
import logging

from dooservice_git import Repo
from dooservice_transport.errors import AgentError
import httpx

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.github.api import RepoAdmin
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .constants import FACTS_REMEMBERED_SECONDS, KEY_SETUP_TIMEOUT_SECONDS
from .domain import ProjectRepo, ReadWith
from .repository import ProjectRepoRepository

log = logging.getLogger(__name__)


class CodeReading:
    def __init__(self, transport: JobTransport, github: RepoAdmin, repos: ProjectRepoRepository) -> None:
        self.transport = transport
        self.github = github
        self.repos = repos

    async def for_branch(self, access: ProjectAccess, branch: str) -> dict:
        """The project's repository goes with the token only when its key is not installed; public
        repositories too, since the project's key is what opens them over SSH. A private repository
        the account administers gets its own key, installed here if missing.
        """
        link = await self.github.links.find(access.project_id)
        token = await self.github.token(access)
        if link is None or not token:
            return {"sealed_token": "", "token_repos": []}
        project_key_on = bool(link.project_deploy_key_id)
        main = Repo.of(f"https://github.com/{link.repo_full_name}")
        if main is not None:
            await self.drop_own_key(access, main)
        through_token = [main.https] if main and not project_key_on else []
        for submodule in await self.github.declared_on(access, branch or link.default_branch) or []:
            repo = submodule.repo
            if repo is None or repo.host != "github.com":
                continue
            known = await self.known(access, token, repo)
            if known.read_with is ReadWith.TOKEN or (known.read_with is ReadWith.PROJECT_KEY and not project_key_on):
                through_token.append(repo.https)
            elif known.read_with is ReadWith.DEPLOY_KEY and not known.authorized_at:
                with contextlib.suppress(AgentError, httpx.HTTPError):
                    await self.key_for(access, repo)
        return {
            "sealed_token": await self.github.sealed(access, through_token) if through_token else "",
            "token_repos": through_token,
        }

    async def drop_own_key(self, access: ProjectAccess, main: Repo) -> None:
        """A never-installed key of its own for the project's repository would be the more specific
        credential on the server and break every clone, so it is removed.
        """
        held = await self.repos.find(access.project_id, main)
        if held is None or not held.public_key or held.authorized_at:
            return
        with contextlib.suppress(AgentError):
            await self.transport.request_agent(
                access.agent_id,
                str(JobKind.SUBMODULE_KEY_DELETE),
                {"project_name": access.mapping.project_name, "repo_url": main.ssh},
                timeout=KEY_SETUP_TIMEOUT_SECONDS,
            )
            await self.repos.forget(access.project_id, main)

    async def known(self, access: ProjectAccess, token: str, repo: Repo) -> ProjectRepo:
        held = await self.repos.find(access.project_id, repo)
        checked = held.checked_at if held is not None and held.private is not None else None
        fresh = timedelta(seconds=FACTS_REMEMBERED_SECONDS)
        if held is not None and checked is not None and datetime.now(UTC) - checked < fresh:
            return held
        return await self.ask(access, token, repo)

    async def ask(self, access: ProjectAccess, token: str, repo: Repo) -> ProjectRepo:
        """A repository GitHub does not show the account is read with its own key: the token could not
        clone it either (a fork of Odoo Enterprise whose owner blocks third-party applications).
        """
        seen = None
        if self.github.client is not None:
            with contextlib.suppress(httpx.HTTPError):
                seen = await self.github.client.find_repo(token, repo.path)
        if seen is None:
            return await self.repos.seen(access.project_id, repo, private=True, admin=True)
        admin = bool((seen.get("permissions") or {}).get("admin"))
        return await self.repos.seen(access.project_id, repo, private=bool(seen.get("private")), admin=admin)

    async def made_key(self, access: ProjectAccess, repo: Repo) -> ProjectRepo | None:
        """Generate its key on the server without telling GitHub.

        The private half never leaves the server; asking again returns the same key.
        """
        reply = await self.transport.request_agent(
            access.agent_id,
            str(JobKind.SUBMODULE_KEY_SETUP),
            {"project_name": access.mapping.project_name, "repo_url": repo.ssh},
            timeout=KEY_SETUP_TIMEOUT_SECONDS,
        )
        await self.repos.keyed(access.project_id, repo, reply.get("public_key", ""), None)
        return await self.repos.find(access.project_id, repo)

    async def key_for(self, access: ProjectAccess, repo: Repo) -> ProjectRepo | None:
        """The private half never leaves the server. A key GitHub refuses is left to be pasted by hand."""
        made = await self.made_key(access, repo)
        public_key = made.public_key if made else ""
        installed = await self.github.install_key(access, repo, public_key)
        log.info("deploy key for %s %s", repo.https, "installed" if installed is not None else "left to be pasted")
        await self.repos.keyed(access.project_id, repo, public_key, installed)
        return await self.repos.find(access.project_id, repo)
