"""Removing deploy keys of ours that no server holds any more.

Only keys titled as this platform titles them for this project are touched: a key a person
installed, or one another project keeps in a shared repository, is never removed.
"""

from __future__ import annotations

import logging

from dooservice_git import Repo
import httpx

from dooservice_orchestrator.modules.github.api import RepoAdmin
from dooservice_orchestrator.modules.github.constants import PROJECT_DEPLOY_KEY_TITLE
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

log = logging.getLogger(__name__)


class OrphanKeys:
    def __init__(self, github: RepoAdmin) -> None:
        self.github = github

    async def prune(self, access: ProjectAccess, repo: Repo, kept: str, main: bool) -> int:
        token = await self.github.token(access)
        client = self.github.client
        wanted = self.material(kept)
        if not token or client is None or not wanted:
            return 0
        titles = {RepoAdmin.key_title(access), *([PROJECT_DEPLOY_KEY_TITLE] if main else [])}
        try:
            keys = await client.get_json(token, f"/repos/{repo.path}/keys", params={"per_page": 100})
            orphans = [
                int(key["id"])
                for key in keys
                if key.get("title") in titles and self.material(str(key.get("key", ""))) != wanted
            ]
            for key_id in orphans:
                await client.delete_deploy_key(token, repo.path, key_id)
        except httpx.HTTPError as error:
            log.info("the orphan keys of %s could not be removed: %s", repo.https, error)
            return 0
        return len(orphans)

    @staticmethod
    def material(public_key: str) -> str:
        """The type and material, which identify the key whatever its comment."""
        return " ".join(public_key.split()[:2])
