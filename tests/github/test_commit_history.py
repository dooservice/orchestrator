"""A deployment keeps the commits it took: kept from the push that brought them, or asked
of GitHub the first time they are shown, and still there once the history is rewritten."""

from __future__ import annotations

import json

from httpx import AsyncClient

from dooservice_orchestrator.modules.github.client import GitHubApiClient
from dooservice_orchestrator.modules.github.config import GitHubConfig
from dooservice_orchestrator.modules.github.models import GitHubCommitModel, GitHubOAuthTokenModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from .test_github import WEBHOOK_SECRET, link_repo, signed_headers

ENV = "6d1f3c2a-9b8e-4f7a-a1c2-3e4f5a6b7c8d"
BEFORE, AFTER = "a" * 40, "b" * 40
PUSHED = {
    "id": AFTER,
    "message": "[ADD] sale: volume discount",
    "timestamp": "2026-10-11T14:20:00Z",
    "url": f"https://github.com/acme/shop/commit/{AFTER}",
    "author": {"name": "Ana Ríos", "username": "ana"},
}


async def linked(factory: Factory, fake_transport: FakeTransport):
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent, name="shop")
    await link_repo(project.project_id, owner.id, {ENV: "main"})
    await GitHubOAuthTokenModel.create(user_id=owner.id, access_token="t", github_user_id=1, github_login="owner")
    fake_transport.replies["query.environments"] = {"environments": [{"id": ENV, "mode": "production"}]}
    fake_transport.replies["query.deployments"] = {
        "deployments": [
            {"id": ENV, "revision": 12, "commit_before": BEFORE, "commit_after": AFTER, "status": "success"}
        ]
    }
    return project


async def push(client: AsyncClient, harness) -> None:
    harness.config.section(GitHubConfig).webhook_secret = WEBHOOK_SECRET
    body = json.dumps(
        {
            "ref": "refs/heads/main",
            "repository": {"full_name": "acme/shop"},
            "before": BEFORE,
            "after": AFTER,
            "commits": [PUSHED],
        }
    ).encode()
    response = await client.post("/webhooks/github", content=body, headers=signed_headers(body))
    assert response.status_code == 200


async def test_a_push_keeps_its_commits_and_the_deployment_shows_them(
    client: AsyncClient, harness, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    project = await linked(factory, fake_transport)
    await push(client, harness)

    async def gone(*_args) -> None:
        return None

    monkeypatch.setattr(GitHubApiClient, "find_commit", gone)
    monkeypatch.setattr(GitHubApiClient, "compare", gone)
    listed = await client.get(f"/api/v2/projects/{project.project_id}/deployments", params={"environment_id": ENV})
    brought = await client.get(
        f"/api/v2/projects/{project.project_id}/deployments/commits",
        params={"environment_id": ENV, "base": BEFORE, "head": AFTER},
    )

    commit = listed.json()["deployments"][0]["commit"]
    assert (commit["message"], commit["author_name"], commit["author_login"]) == (PUSHED["message"], "Ana Ríos", "ana")
    assert brought.json() == {"known": True, "commits": [commit]}


async def test_a_commit_nobody_pushed_is_asked_of_github_once(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    project = await linked(factory, fake_transport)
    asked: list[str] = []

    async def described(_client, _token, _repo, sha) -> dict:
        asked.append(sha)
        return {
            "sha": sha,
            "html_url": "u",
            "author": {"login": "ana", "avatar_url": "a"},
            "commit": {"message": "[FIX] stock", "author": {"name": "Ana Ríos", "date": "2026-10-11"}},
        }

    monkeypatch.setattr(GitHubApiClient, "find_commit", described)
    for _ in range(2):
        await client.get(f"/api/v2/projects/{project.project_id}/deployments", params={"environment_id": ENV})

    assert asked == [AFTER]
    assert await GitHubCommitModel.filter(sha=AFTER).count() == 1


async def test_what_github_no_longer_has_and_was_never_kept_is_not_described(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    project = await linked(factory, fake_transport)

    async def gone(*_args) -> None:
        return None

    monkeypatch.setattr(GitHubApiClient, "find_commit", gone)
    monkeypatch.setattr(GitHubApiClient, "compare", gone)
    listed = await client.get(f"/api/v2/projects/{project.project_id}/deployments", params={"environment_id": ENV})
    brought = await client.get(
        f"/api/v2/projects/{project.project_id}/deployments/commits",
        params={"environment_id": ENV, "base": BEFORE, "head": AFTER},
    )

    assert listed.json()["deployments"][0]["commit"] is None
    assert brought.json() == {"known": False, "commits": []}


async def test_a_commit_github_no_longer_has_is_not_asked_on_every_look(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    project = await linked(factory, fake_transport)
    asked: list[str] = []

    async def gone(_client, _token, _repo, sha) -> None:
        asked.append(sha)

    monkeypatch.setattr(GitHubApiClient, "find_commit", gone)
    for _ in range(3):
        await client.get(f"/api/v2/projects/{project.project_id}/deployments", params={"environment_id": ENV})

    assert asked == [AFTER]
