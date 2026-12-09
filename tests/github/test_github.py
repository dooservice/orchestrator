from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import httpx
from httpx import AsyncClient

from dooservice_orchestrator.modules.github.client import GitHubApiClient
from dooservice_orchestrator.modules.github.config import GitHubConfig
from dooservice_orchestrator.modules.github.models import ProjectGitHubModel
from dooservice_orchestrator.modules.github.repository import GitHubLinkRepository, GitHubTokenRepository
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

WEBHOOK_SECRET = "wh-secret"


def signed_headers(body: bytes, secret: str = WEBHOOK_SECRET, event: str = "push") -> dict[str, str]:
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": signature, "X-GitHub-Event": event, "Content-Type": "application/json"}


def push_body(repo_full_name: str, branch: str, commit: str = "abc123") -> bytes:
    return json.dumps(
        {"ref": f"refs/heads/{branch}", "repository": {"full_name": repo_full_name}, "after": commit}
    ).encode()


async def link_repo(project_id: uuid.UUID, owner_id: uuid.UUID, env_branch_map: dict[str, str]) -> None:
    await ProjectGitHubModel.create(
        project_id=project_id,
        owner_user_id=owner_id,
        repo_full_name="acme/shop",
        repo_id=42,
        default_branch="main",
        env_branch_map=env_branch_map,
    )


async def test_webhook_requires_valid_signature(client: AsyncClient, harness) -> None:
    harness.config.section(GitHubConfig).webhook_secret = WEBHOOK_SECRET
    body = push_body("acme/shop", "main")

    unsigned = await client.post("/webhooks/github", content=body, headers=signed_headers(body, "wrong"))
    assert unsigned.status_code == 401


async def test_webhook_dispatches_git_pull_per_env(
    client: AsyncClient, harness, factory: Factory, fake_transport: FakeTransport
) -> None:
    harness.config.section(GitHubConfig).webhook_secret = WEBHOOK_SECRET
    owner = await factory.user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent, name="shop")
    await link_repo(project.project_id, owner.id, {"env-1": "main", "env-2": "main", "env-3": "develop"})

    body = push_body("acme/shop", "main")
    response = await client.post("/webhooks/github", content=body, headers=signed_headers(body))
    assert response.status_code == 200
    dispatched = response.json()["dispatched"]
    assert {entry["environment_id"] for entry in dispatched} == {"env-1", "env-2"}
    assert all(kind == "git.pull" for target, kind, args in fake_transport.dispatches)
    assert await JobModel.filter(kind="git.pull").count() == 2


async def test_webhook_ignores_non_push_and_unknown_repo(client: AsyncClient, harness) -> None:
    harness.config.section(GitHubConfig).webhook_secret = WEBHOOK_SECRET
    body = push_body("ghost/repo", "main")

    ping = await client.post("/webhooks/github", content=body, headers=signed_headers(body, event="ping"))
    assert ping.json()["ignored"] is True

    unknown = await client.post("/webhooks/github", content=body, headers=signed_headers(body))
    assert unknown.json()["dispatched"] == []


async def test_the_deploy_key_of_a_projects_own_repository(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The project's own repository's, not a submodule's: that one lives in addons."""
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent, name="shop")
    await link_repo(project.project_id, owner.id, {})
    base = f"/api/v2/projects/{project.project_id}"

    empty = await client.get(f"{base}/deploy-key")
    assert empty.json() == {
        "public_key": None,
        "exists": False,
        "installed": False,
        "checked_at": None,
    }, "nadie lo ha mirado, que no es lo mismo que mirarlo y ver que falta"

    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 PROJECT"}
    created = await client.post(f"{base}/deploy-key")
    assert created.json()["public_key"] == "ssh-ed25519 PROJECT"
    assert created.json()["exists"] is True
    assert created.json()["installed"] is False, "sin cuenta conectada se genera igual"
    assert created.json()["checked_at"], "y generarla es haberlo mirado"
    assert (await client.get(f"{base}/deploy-key")).json()["exists"] is True


async def test_connection_status_disconnected(client: AsyncClient, factory: Factory, harness) -> None:
    harness.config.section(GitHubConfig).client_id = "cid"
    harness.config.section(GitHubConfig).client_secret = "csecret"
    await factory.signed_in_user("user@example.com")

    status = await client.get("/api/v2/github/connection")
    assert status.status_code == 200
    assert status.json()["connected"] is False

    orgs = await client.get("/api/v2/github/orgs")
    assert orgs.status_code == 409
    assert orgs.json()["code"] == "github_not_connected"


async def test_github_routes_require_configuration(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("user@example.com")
    response = await client.get("/api/v2/github/orgs")
    assert response.status_code == 503
    assert response.json()["code"] == "github_not_configured"


async def test_the_project_key_is_installed_in_its_repository(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Generating it without installing it leaves it waiting for somebody to paste it, and
    meanwhile the project cannot clone: that is how several ended up without one and
    nothing said so.
    """
    owner = await factory.signed_in_user("keys@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    await GitHubTokenRepository(None).save(
        owner.id, access_token="ghp_x", scopes="repo", github_user_id=1, github_login="josue", avatar_url=""
    )
    await GitHubLinkRepository().save(project.project_id, owner.id, "acme/erp", 42, "main", None)
    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 DEL-PROYECTO"}
    puestas: list[tuple] = []

    async def install(self, token, repo, title, public_key, read_only=True) -> int:
        puestas.append((repo, title, public_key))
        return 31

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", install)
    created = await client.post(f"/api/v2/projects/{project.project_id}/deploy-key")
    held = await client.get(f"/api/v2/projects/{project.project_id}/deploy-key")

    assert created.status_code == 200, created.text
    assert puestas == [("acme/erp", "dooservice-demo-deploy", "ssh-ed25519 DEL-PROYECTO")]
    assert created.json()["installed"] is True
    assert held.json()["installed"] is True


async def test_a_key_already_in_the_repository_counts_as_installed(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """GitHub refuses a key that is already installed, and that answer is not a failure: it
    was already there. Treating it as one left the screen saying "not in the repository
    yet" about a key that was, pasted by hand.
    """
    owner = await factory.signed_in_user("already@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    await GitHubTokenRepository(None).save(
        owner.id, access_token="ghp_x", scopes="repo", github_user_id=1, github_login="josue", avatar_url=""
    )
    await GitHubLinkRepository().save(project.project_id, owner.id, "acme/erp", 42, "main", None)
    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 YA-PEGADA"}

    async def refused(self, token, repo, title, public_key, read_only=True) -> int:
        raise httpx.HTTPStatusError(
            "422", request=httpx.Request("POST", "https://api.github.com"), response=httpx.Response(422)
        )

    async def already_there(self, token: str, repo_full_name: str, public_key: str) -> int:
        return 88

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", refused)
    monkeypatch.setattr(GitHubApiClient, "find_deploy_key", already_there)
    created = await client.post(f"/api/v2/projects/{project.project_id}/deploy-key")

    assert created.status_code == 200, created.text
    assert created.json()["installed"] is True, "estaba puesta, y eso es lo que hay que decir"


async def a_project_with_github(factory: Factory, email: str) -> tuple:
    owner = await factory.signed_in_user(email)
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    await GitHubTokenRepository(None).save(
        owner.id, access_token="ghp_x", scopes="repo", github_user_id=1, github_login="josue", avatar_url=""
    )
    await GitHubLinkRepository().save(project.project_id, owner.id, "acme/erp", 42, "main", None)
    return owner, project


async def test_verifying_says_whether_the_key_is_really_in_the_repository(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """What is stored here is what happened when we installed it, and that ages: somebody
    could paste it by hand or remove it later. Saying it is installed takes looking.
    """
    _, project = await a_project_with_github(factory, "verify@example.com")
    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 LA-DEL-PROYECTO"}

    async def refused(self, token, repo, title, public_key, read_only=True) -> int:
        raise httpx.HTTPStatusError(
            "403", request=httpx.Request("POST", "https://api.github.com"), response=httpx.Response(403)
        )

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", refused)
    created = await client.post(f"/api/v2/projects/{project.project_id}/deploy-key")

    async def pegada_a_mano(self, token: str, repo_full_name: str, public_key: str) -> int:
        return 91

    monkeypatch.setattr(GitHubApiClient, "find_deploy_key", pegada_a_mano)
    verified = await client.post(f"/api/v2/projects/{project.project_id}/deploy-key/verify")
    held = await client.get(f"/api/v2/projects/{project.project_id}/deploy-key")

    assert created.json()["installed"] is False, "no se pudo instalar, y no se afirma otra cosa"
    assert verified.json()["installed"] is True, "pero alguien la pegó, y mirarlo lo dice"
    assert held.json()["installed"] is True, "y queda apuntado"


async def test_verifying_a_key_nobody_put_there_says_that_too(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    _, project = await a_project_with_github(factory, "missing@example.com")
    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 LA-DEL-PROYECTO"}

    async def nothing(self, *args, **kwargs) -> int:
        return 0

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", nothing)
    monkeypatch.setattr(GitHubApiClient, "find_deploy_key", nothing)
    await client.post(f"/api/v2/projects/{project.project_id}/deploy-key")

    verified = await client.post(f"/api/v2/projects/{project.project_id}/deploy-key/verify")

    assert verified.json()["exists"] is True
    assert verified.json()["installed"] is False


async def test_verifying_the_key_from_one_environment_verifies_it_for_the_project(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """A deploy key belongs to a repository and all its branches, so checking it from
    production leaves it checked in staging too. When that fact lived on the screen, each
    environment said "not verified" again with the same key in front of it.
    """
    _, project = await a_project_with_github(factory, "shared@example.com")
    fake_transport.replies["project_key.setup"] = {"public_key": "ssh-ed25519 LA-DEL-PROYECTO"}

    async def nothing(self, *args, **kwargs) -> int:
        return 0

    async def found(self, token: str, repo_full_name: str, public_key: str) -> int:
        return 12

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", nothing)
    await client.post(f"/api/v2/projects/{project.project_id}/deploy-key")

    monkeypatch.setattr(GitHubApiClient, "find_deploy_key", found)
    await client.post(f"/api/v2/projects/{project.project_id}/deploy-key/verify")
    # Another visit, another environment, another tab: what is known does not depend on who looks.
    held = await client.get(f"/api/v2/projects/{project.project_id}/deploy-key")

    assert held.json()["installed"] is True
    assert held.json()["checked_at"], "y cuándo se supo"
