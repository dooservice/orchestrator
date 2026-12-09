"""Where an environment's submodules and its branch on GitHub part ways.

The branch's `.gitmodules` decides what an environment loads; the list kept here is what the
last checkout found on disk and lags behind it. An update never moves either side: the next
deployment settles both. When GitHub cannot be read, the list is taken as it is.
"""

from __future__ import annotations

import uuid

from dooservice_git import Submodule as Declared
import msgspec

from dooservice_orchestrator.modules.github.api import RepoAdmin
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .domain import OnGitHub, Submodule, SubmoduleState


class GitHubDrift(msgspec.Struct):
    declared: dict[str, Declared] | None
    held: list[Submodule]

    @classmethod
    async def read(
        cls, github: RepoAdmin, access: ProjectAccess, environment_id: str, held: list[Submodule]
    ) -> GitHubDrift:
        declared = await github.declared(access, environment_id)
        return cls({one.path: one for one in declared} if declared is not None else None, held)

    def on_github(self, submodule: Submodule) -> OnGitHub:
        if self.declared is None or submodule.path in self.declared:
            return OnGitHub.DECLARED
        return OnGitHub.REMOVED

    def kept(self) -> list[Submodule]:
        return [one for one in self.held if self.on_github(one) is OnGitHub.DECLARED]

    def added(self, project_id: uuid.UUID, environment_id: str) -> list[Submodule]:
        on_disk = {one.path for one in self.held}
        return [
            Submodule(
                id=uuid.uuid5(uuid.NAMESPACE_URL, f"{environment_id}/{one.path}"),
                project_id=project_id,
                environment_id=environment_id,
                repo=one.repo,
                path=one.path,
                branch=one.branch,
                commit="",
                state=SubmoduleState.MISSING,
                synced_at=None,
            )
            for one in (self.declared or {}).values()
            if one.path not in on_disk
        ]

    @property
    def apart(self) -> bool:
        return len(self.kept()) < len(self.held) or bool(self.added(uuid.UUID(int=0), ""))
