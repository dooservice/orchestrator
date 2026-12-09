from __future__ import annotations

import logging
import uuid

from dooservice_git import Repo

from dooservice_orchestrator.modules.github.api import GitHubLinkRepository
from dooservice_orchestrator.modules.resources.api import UsageRepository

from .repository import ProjectRepoRepository, SubmoduleRepository

log = logging.getLogger(__name__)


class SubmoduleReports:
    async def take(self, environment_id: str, result: dict) -> None:
        reported = result.get("submodules")
        if not environment_id or not isinstance(reported, list):
            return
        project_id = await self.project_of(environment_id)
        if project_id is None:
            log.warning("a checkout of %s reported its submodules, and no project has it", environment_id)
            return
        await SubmoduleRepository.replace(project_id, environment_id, reported)
        for entry in reported:
            repo = Repo.of(str(entry.get("url", "")))
            if repo is not None and entry.get("checked_out"):
                await ProjectRepoRepository.authorized(project_id, repo)

    @staticmethod
    async def project_of(environment_id: str) -> uuid.UUID | None:
        """Found from the environment's last reading, or, for one too new to have reported,
        from the branch map of the repository it was created from.
        """
        try:
            reading = await UsageRepository.reading(uuid.UUID(environment_id))
        except ValueError:
            return None
        if reading is not None:
            return reading.project_id
        return await GitHubLinkRepository().project_with_environment(environment_id)
