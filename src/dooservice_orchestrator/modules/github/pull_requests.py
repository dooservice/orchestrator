from __future__ import annotations

import httpx

from dooservice_orchestrator.modules.projects.domain import ProjectId

from .client import GitHubApiClient
from .constants import CONTAINED_STATUSES
from .repository import GitHubLinkRepository, GitHubTokenRepository


class PullRequests:
    def __init__(self, client: GitHubApiClient, links: GitHubLinkRepository, tokens: GitHubTokenRepository) -> None:
        self.client = client
        self.links = links
        self.tokens = tokens

    async def token(self, project_id: ProjectId) -> str:
        link = await self.links.find(project_id)
        token = await self.tokens.find(link.owner_user_id) if link else None
        return token.access_token if token else ""

    async def contains(self, project_id: ProjectId, commit: str, head: str) -> bool:
        link = await self.links.find(project_id)
        token = await self.token(project_id)
        if link is None or not token or not commit or not head:
            return False
        try:
            compared = await self.client.compare(token, link.repo_full_name, commit, head)
        except httpx.HTTPError:
            return False
        return bool(compared) and compared.get("status") in CONTAINED_STATUSES
