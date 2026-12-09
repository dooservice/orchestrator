"""The commits a project's deployments brought, kept from the first moment they are seen.

Pushed commits are kept on delivery, so a later force-push does not erase what a
deployment took. Others are asked of the API when first shown and kept the same way;
one never kept that GitHub no longer has shows only its hash.
"""

from __future__ import annotations

import asyncio

from dooservice_orchestrator.modules.projects.domain import ProjectId, RepoCommit

from .answers import GitHubAnswers
from .client import GitHubApiClient
from .commit_shapes import CommitShapes
from .constants import NO_COMMIT, PUSH_COMMITS_LIMIT
from .models import GitHubCommitModel, GitHubCommitRangeModel
from .repository import GitHubLinkRepository, GitHubTokenRepository


class CommitHistory:
    def __init__(self, client: GitHubApiClient, links: GitHubLinkRepository, tokens: GitHubTokenRepository) -> None:
        self.client = client
        self.links = links
        self.tokens = tokens
        self.answers = GitHubAnswers()

    async def keep_push(self, repo_full_name: str, payload: dict) -> None:
        """The range is kept only when the push carried all of its commits."""
        commits = payload.get("commits") or []
        for pushed in commits:
            await CommitShapes.keep(repo_full_name, CommitShapes.from_push(pushed))
        base, head = payload.get("before", ""), payload.get("after", "")
        if base and head and base != NO_COMMIT and len(commits) < PUSH_COMMITS_LIMIT:
            await GitHubCommitRangeModel.get_or_create(
                repo_full_name=repo_full_name, base=base, head=head, defaults={"shas": [c["id"] for c in commits]}
            )

    async def of(self, project_id: ProjectId, shas: list[str]) -> dict[str, RepoCommit]:
        repo, token = await self.reach(project_id)
        if not repo:
            return {}
        kept = {row.sha: row for row in await GitHubCommitModel.filter(repo_full_name=repo, sha__in=shas)}
        missing = [sha for sha in dict.fromkeys(shas) if sha and sha not in kept and token]
        asked = [self.answers.asked(f"{repo}@{sha}", self.finding(token, repo, sha)) for sha in missing]
        for described in await asyncio.gather(*asked):
            if described is not None:
                row = await CommitShapes.keep(repo, CommitShapes.from_api(described))
                kept[row.sha] = row
        return {sha: CommitShapes.struct(row) for sha, row in kept.items()}

    async def between(self, project_id: ProjectId, base: str, head: str) -> list[RepoCommit] | None:
        """Oldest first; None when it can no longer be known."""
        repo, token = await self.reach(project_id)
        if not repo:
            return None
        known = await GitHubCommitRangeModel.get_or_none(repo_full_name=repo, base=base, head=head)
        if known is None and token:
            compared = await self.answers.asked(
                f"{repo}@{base}...{head}", lambda: self.client.compare(token, repo, base, head)
            )
            if compared is None:
                return None
            shas = [(await CommitShapes.keep(repo, CommitShapes.from_api(c))).sha for c in compared.get("commits", [])]
            known = await GitHubCommitRangeModel.create(repo_full_name=repo, base=base, head=head, shas=shas)
        if known is None:
            return None
        found = await self.of(project_id, list(known.shas))
        return [found[sha] for sha in known.shas if sha in found]

    async def reach(self, project_id: ProjectId) -> tuple[str, str]:
        link = await self.links.find(project_id)
        if link is None:
            return "", ""
        token = await self.tokens.find(link.owner_user_id)
        return link.repo_full_name, token.access_token if token else ""

    def finding(self, token: str, repo: str, sha: str):
        return lambda: self.client.find_commit(token, repo, sha)
