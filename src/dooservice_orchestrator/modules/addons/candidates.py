"""Repositories of the connected account offered for adding.

Cached per project for a few minutes because the screen filters as somebody types. Typed words
are also searched on GitHub, since the listing leaves some out, forks among them.
"""

from __future__ import annotations

import contextlib
import time
from typing import ClassVar

import httpx
import msgspec

from dooservice_orchestrator.modules.github.api import RepoAdmin
from dooservice_orchestrator.modules.projects.domain import ProjectAccess


class Candidate(msgspec.Struct):
    full_name: str
    private: bool
    fork: bool
    description: str


class RepositoryCandidates:
    remembered_for = 300.0
    listed: ClassVar[dict[str, tuple[float, list[Candidate]]]] = {}

    def __init__(self, admin: RepoAdmin) -> None:
        self.admin = admin

    async def matching(self, access: ProjectAccess, query: str = "") -> list[Candidate]:
        """Only for somebody who may bring a new repository in: the listing includes the connected
        account's private repositories.
        """
        if not await self.admin.may_bring_new(access):
            return []
        words = query.lower().split()
        listed = [one for one in await self.of_project(access) if all(word in one.full_name.lower() for word in words)]
        if not words:
            return listed
        known = {one.full_name.lower() for one in listed}
        return listed + [one for one in await self.searched(access, query) if one.full_name.lower() not in known]

    async def searched(self, access: ProjectAccess, query: str) -> list[Candidate]:
        token = await self.admin.token(access)
        client = self.admin.client
        if not token or client is None:
            return []
        with contextlib.suppress(httpx.HTTPError):
            owner, _, name = query.strip().rpartition("/")
            if owner:
                owners = [owner]
            else:
                owners = [(await client.get_user(token))["login"]]
                owners += [org["login"] for org in await client.list_orgs(token)]
            return [self.candidate(repo) for repo in await client.search_repos(token, name, owners)]
        return []

    @staticmethod
    def candidate(repo: dict) -> Candidate:
        return Candidate(
            full_name=repo["full_name"],
            private=bool(repo.get("private")),
            fork=bool(repo.get("fork")),
            description=repo.get("description") or "",
        )

    async def of_project(self, access: ProjectAccess) -> list[Candidate]:
        key = str(access.project_id)
        listed_at, candidates = self.listed.get(key, (0.0, []))
        if time.monotonic() - listed_at < self.remembered_for:
            return candidates
        token = await self.admin.token(access)
        if not token or self.admin.client is None:
            return []
        repos = await self.admin.client.list_repos(token)
        candidates = [self.candidate(repo) for repo in repos]
        self.listed[key] = (time.monotonic(), candidates)
        return candidates
