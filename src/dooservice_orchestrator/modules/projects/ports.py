from __future__ import annotations

from typing import Protocol
import uuid

from .domain import GitHubLink, LinkedRepo, ProjectAccess, ProjectId, RepoCommit, VerifiedRepo


class ProjectQuotaPort(Protocol):
    """Whether the organization has room for another project.

    Another module may set how many projects an organization keeps; this module decides what
    counts as a project, so the count is passed in.
    """

    async def ensure_room_for_project(self, org_id: uuid.UUID, using: int) -> None: ...


class ProjectHoldPort(Protocol):
    """The stage at which another module holds a project, in that module's own words, or
    None when it may be used as usual. Unrelated to `locked`, which is set by hand."""

    async def stage_of(self, org_id: uuid.UUID, project_id: uuid.UUID) -> str | None: ...

    async def stages_of(self, org_id: uuid.UUID, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, str | None]: ...


class NoProjectQuota:
    """The default: an organization has room for any number of projects."""

    async def ensure_room_for_project(self, org_id: uuid.UUID, using: int) -> None:
        return None


class NoProjectHold:
    """The default: no project is ever held."""

    async def stage_of(self, org_id: uuid.UUID, project_id: uuid.UUID) -> str | None:
        return None

    async def stages_of(self, org_id: uuid.UUID, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, str | None]:
        return dict.fromkeys(project_ids)


class GitHubIntegrationPort(Protocol):
    async def verify_repo(self, user_id: uuid.UUID, repo_full_name: str, repo_id: int) -> VerifiedRepo: ...

    async def link_repo(
        self,
        project_id: ProjectId,
        user_id: uuid.UUID,
        repo_full_name: str,
        repo_id: int,
        default_branch: str,
        public_key: str | None,
    ) -> LinkedRepo | None: ...

    async def save_env_branch(self, project_id: ProjectId, environment_id: uuid.UUID, branch: str) -> None: ...

    async def cleanup_project(self, project_id: ProjectId) -> None: ...

    async def find_link(self, project_id: ProjectId) -> GitHubLink | None: ...

    async def ensure_env_branch(self, project_id: ProjectId, branch: str, source_branch: str) -> None: ...

    async def commits(self, project_id: ProjectId, shas: list[str]) -> dict[str, RepoCommit]: ...

    async def commits_between(self, project_id: ProjectId, base: str, head: str) -> list[RepoCommit] | None: ...

    async def sealed_token(self, project_id: ProjectId, agent_pk: uuid.UUID) -> str: ...

    async def contains(self, project_id: ProjectId, commit: str, head: str) -> bool: ...


class CodeReadingPort(Protocol):
    """How a job that brings code onto a server reads each repository.

    The result goes into the job as is: `sealed_token`, the account's token sealed for that
    server, and `token_repos`, the repositories it covers. Every other repository is read with a key.
    """

    async def for_branch(self, access: ProjectAccess, branch: str) -> dict: ...

    async def forget_environment(self, environment_id: str) -> None: ...


class ProjectResourcesPort(Protocol):
    """Records what a project runs.

    `create` runs in the project's creating transaction: provisioning sizes the container
    from it, so a project without the row boots wrong or not at all.
    """

    async def create(self, project_id: uuid.UUID, production_workers: int) -> None: ...

    async def claim_room(self, agent_pk: uuid.UUID, environment_id: uuid.UUID, workers: int) -> None:
        """Refuse an instance the server cannot hold, and reserve the memory of one it can."""
        ...

    async def release_room(self, agent_pk: uuid.UUID, environment_id: uuid.UUID) -> None: ...

    async def room_belongs(self, environment_id: uuid.UUID, project_id: uuid.UUID) -> None:
        """Ties the reserved room to the project, so deleting the project frees it."""
        ...
