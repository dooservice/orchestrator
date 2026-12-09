"""A repository is linked to a project only by somebody GitHub lets push to it, and only the
very repository they named."""

from __future__ import annotations

from typing import cast
import uuid

from dooservice_kernel.config import Config
from dooservice_kernel.sections import SessionConfig
import pytest

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.github.client import GitHubApiClient
from dooservice_orchestrator.modules.github.domain import GitHubToken
from dooservice_orchestrator.modules.github.errors import GitHubNotConnectedError, RepoNotAccessibleError
from dooservice_orchestrator.modules.github.repository import GitHubLinkRepository, GitHubTokenRepository
from dooservice_orchestrator.modules.github.service import GitHubIntegrationService

USER = uuid.uuid4()


class Tokens:
    def __init__(self, connected: bool) -> None:
        self.connected = connected

    async def find(self, user_id: uuid.UUID) -> GitHubToken | None:
        return GitHubToken(USER, "gho_x", "repo", 1, "ana", "") if self.connected else None


class Repos:
    def __init__(self, found: dict | None) -> None:
        self.found = found

    async def find_repo(self, token: str, repo_full_name: str) -> dict | None:
        return self.found


def service(found: dict | None, connected: bool = True) -> GitHubIntegrationService:
    return GitHubIntegrationService(
        Config(session=SessionConfig(secret="x")),
        cast("GitHubApiClient", Repos(found)),
        GitHubLinkRepository(),
        cast("GitHubTokenRepository", Tokens(connected)),
        cast("JobTransport", None),
    )


def repo(push: bool, repo_id: int = 7) -> dict:
    return {"id": repo_id, "full_name": "Acme/Shop", "default_branch": "main", "permissions": {"push": push}}


async def test_somebody_who_may_push_links_it_by_the_name_github_gives() -> None:
    verified = await service(repo(push=True)).verify_repo(USER, "acme/shop", 7)

    assert (verified.repo_full_name, verified.repo_id, verified.default_branch) == ("Acme/Shop", 7, "main")


@pytest.mark.parametrize("found", [None, repo(push=False), repo(push=True, repo_id=8)])
async def test_a_repository_they_cannot_push_to_or_another_one_is_refused(found: dict | None) -> None:
    with pytest.raises(RepoNotAccessibleError):
        await service(found).verify_repo(USER, "acme/shop", 7)


async def test_without_github_connected_nothing_is_linked() -> None:
    with pytest.raises(GitHubNotConnectedError):
        await service(repo(push=True), connected=False).verify_repo(USER, "acme/shop", 7)
