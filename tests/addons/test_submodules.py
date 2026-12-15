"""The submodules of an environment, and how each repository is read.

One kind of addon, declared in the project's repository as `git@github.com:owner/name.git`.
How each repository is read is decided from what GitHub says about it, and sent with every
job that brings code in: a public one with the project's key, a private one the account
administers with a deploy key of its own, and one it only collaborates on with its token.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
import uuid

from dooservice_git import Repo
import httpx
from httpx import AsyncClient
import nacl.public

from dooservice_orchestrator.modules.addons.domain import ReadWith
from dooservice_orchestrator.modules.addons.models import RepoKeyModel, SubmoduleModel
from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.addons.repository import ProjectRepoRepository
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.github.client import GitHubApiClient
from dooservice_orchestrator.modules.github.models import ProjectGitHubModel
from dooservice_orchestrator.modules.github.repository import GitHubLinkRepository, GitHubTokenRepository
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.modules.resources.models import UsageCurrentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeOutcomes, FakeTransport

TOKEN = "ghp_secret_token_1234"
SEALING = nacl.public.PrivateKey.generate()
PUBLIC_SEALING_KEY = base64.b64encode(bytes(SEALING.public_key)).decode()

GITMODULES = """
[submodule "contoso/odoo-pos"]
\tpath = contoso/odoo-pos
\turl = git@github.com:contoso/odoo-pos.git
\tbranch = main
[submodule "git-altamira/neomed"]
\tpath = git-altamira/neomed
\turl = git@github.com:git-altamira/neomed.git
\tbranch = main
[submodule "OCA/web"]
\tpath = OCA/web
\turl = git@github.com:OCA/web.git
\tbranch = 18.0
[submodule "enterprise"]
\tpath = enterprise
\turl = git@github.com:contoso/enterprise.git
\tbranch = 18.0
"""

SEEN = {
    "contoso/odoo-pos": {"private": True, "permissions": {"admin": True}},
    "git-altamira/neomed": {"private": True, "permissions": {"admin": False, "pull": True}},
    "OCA/web": {"private": False, "permissions": {"admin": False}},
}


def opened(sealed: str) -> str:
    return nacl.public.SealedBox(SEALING).decrypt(base64.b64decode(sealed)).decode() if sealed else ""


class GitHub:
    """What GitHub answers, and what was asked of it."""

    def __init__(self, monkeypatch, gitmodules: str = GITMODULES) -> None:
        self.gitmodules = gitmodules
        self.declared: list[tuple] = []
        self.undeclared: list[tuple] = []
        self.pointed: list[tuple] = []
        self.links: dict[str, str] = {}
        self.installed: list[tuple] = []
        github = self

        async def find_repo(self, token, path):
            return {name.lower(): seen for name, seen in SEEN.items()}.get(path.lower())

        async def read_gitmodules(self, token, repo_full_name, ref):
            return github.gitmodules

        async def get_branch_sha(self, token, repo_full_name, branch):
            return "cafe1234cafe1234"

        async def declare_submodule(self, token, repo_full_name, branch, path, url, sha, content):
            github.declared.append((repo_full_name, branch, path, url, sha, content))
            github.gitmodules = content
            return "made"

        async def undeclare_submodule(self, token, repo_full_name, branch, path, content):
            github.undeclared.append((repo_full_name, branch, path))
            return "made"

        async def point_submodules(self, token, repo_full_name, branch, moves, message):
            github.pointed.append((repo_full_name, branch, moves, message))
            github.links.update(moves)
            return "made"

        async def gitlink(self, token, repo_full_name, branch, path):
            return github.links.get(path, "0ld")

        async def add_deploy_key(self, token, path, title, public_key):
            github.installed.append((path, public_key))
            return 77

        async def find_deploy_key(self, token, path, public_key):
            return 77 if (path, public_key) in github.installed else 0

        for name, fake in locals().copy().items():
            if callable(fake) and name in dir(GitHubApiClient):
                monkeypatch.setattr(GitHubApiClient, name, fake)


async def ready(factory: Factory, transport: FakeTransport, project_key_on: bool = True):
    owner = await factory.signed_in_user("submodules@example.com")
    agent = await factory.agent(sealing_key=PUBLIC_SEALING_KEY)
    project = await factory.project(owner, agent, repo_full_name="contoso/storefront")
    await GitHubTokenRepository(None).save(
        owner.id, access_token=TOKEN, scopes="repo", github_user_id=1, github_login="josue", avatar_url=""
    )
    await GitHubLinkRepository().save(project.project_id, owner.id, "contoso/storefront", 42, "main", None)
    environment_id = str(uuid.uuid4())
    await ProjectGitHubModel.filter(project_id=project.project_id).update(
        env_branch_map={environment_id: "main"}, project_deploy_key_id=5 if project_key_on else None
    )
    await UsageCurrentModel.create(
        environment_id=uuid.UUID(environment_id),
        org_id=project.org_id,
        agent_id=agent.id,
        project_id=project.project_id,
        workers=1,
        mode="production",
        runtime_state="running",
        db_bytes=0,
        received_at=datetime.now(UTC),
    )
    transport.replies["submodule_key.setup"] = {"public_key": "ssh-ed25519 AAAAPOS"}
    return project, environment_id


def url(project, environment_id: str, tail: str = "") -> str:
    return f"/api/v2/projects/{project.project_id}/environments/{environment_id}/submodules{tail}"


def last_sync(transport: FakeTransport) -> dict:
    return next(args for _, kind, args in reversed(transport.dispatches) if kind == "submodule.sync")


async def test_each_repository_is_read_the_way_github_says_it_can_be(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Public with the project's key, private and ours with its own key, someone else's
    with the token: only the last one is named for the token."""
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)

    started = await client.post(url(project, environment_id, "/sync"))

    assert started.status_code == 202, started.text
    args = last_sync(fake_transport)
    assert args["token_repos"] == ["https://github.com/git-altamira/neomed"]
    assert opened(args["sealed_token"]) == TOKEN
    assert ("contoso/odoo-pos", "ssh-ed25519 AAAAPOS") in github.installed
    point_of_sale = Repo.of("git@github.com:contoso/odoo-pos.git")
    assert point_of_sale is not None
    pos = await ProjectRepoRepository.find(project.project_id, point_of_sale)
    assert pos is not None
    assert pos.authorized_at is not None
    assert pos.deploy_key_id == 77


async def test_a_repository_github_does_not_show_is_read_with_its_own_key(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """The fork of Odoo Enterprise: GitHub hides it from third-party applications, so the
    token that cannot see it cannot clone it either. Only its deploy key opens it."""
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)

    await client.post(url(project, environment_id, "/sync"))

    assert "https://github.com/contoso/enterprise" not in last_sync(fake_transport)["token_repos"]
    assert "contoso/enterprise" in [path for path, _ in github.installed]
    fork = Repo.of("git@github.com:contoso/enterprise.git")
    assert fork is not None
    enterprise = await ProjectRepoRepository.find(project.project_id, fork)
    assert enterprise is not None
    assert enterprise.read_with is ReadWith.DEPLOY_KEY


async def test_without_the_project_key_public_repositories_and_its_own_go_with_the_token(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """The project's key is what opens public repositories over SSH; when it is not on its
    repository GitHub does not take it, and the token is what is left."""
    GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport, project_key_on=False)

    await client.post(url(project, environment_id, "/sync"))

    assert sorted(last_sync(fake_transport)["token_repos"]) == [
        "https://github.com/contoso/storefront",
        "https://github.com/git-altamira/neomed",
        "https://github.com/oca/web",
    ]


async def test_a_submodule_is_declared_over_ssh_at_owner_and_name(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch, gitmodules="")
    project, environment_id = await ready(factory, fake_transport)
    pos = {"repo_url": "git@github.com:contoso/odoo-pos.git"}
    await client.post(url(project, environment_id, "/install-key"), json=pos)

    added = await client.post(
        url(project, environment_id),
        json={"repo_url": "https://github.com/contoso/odoo-pos", "branch": "v18.2"},
    )

    assert added.status_code == 202, added.text
    [(repo, branch, path, address, sha, content)] = github.declared
    assert (repo, branch, path, address, sha) == (
        "contoso/storefront",
        "main",
        "contoso/odoo-pos",
        "git@github.com:contoso/odoo-pos.git",
        "cafe1234cafe1234",
    )
    assert "branch = v18.2" in content
    assert github.installed, "its key was installed before, by somebody pressing Install"
    assert last_sync(fake_transport)["fetch_repository"] is True


async def test_a_path_or_repository_already_declared_is_refused(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)

    again = await client.post(
        url(project, environment_id), json={"repo_url": "git@github.com:OCA/web.git", "branch": "18.0"}
    )

    assert again.status_code == 409
    assert again.json()["code"] == "addon_already_here"
    assert github.declared == []


async def test_the_list_is_what_the_checkout_found(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Whatever job brought the code in — a sync, a deploy — its report becomes the list."""
    GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    await client.post(url(project, environment_id, "/sync"))
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, project.agent_id, None, "git.pull", environment_id)

    await ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    ).hand_over(
        await JobRepository().get(job_id),
        {
            "commit": "abc",
            "submodules": [
                {
                    "url": "git@github.com:OCA/web.git",
                    "path": "OCA/web",
                    "branch": "18.0",
                    "checked_out": True,
                    "commit": "b3a2c1d00000",
                },
                {
                    "url": "git@github.com:git-altamira/neomed.git",
                    "path": "git-altamira/neomed",
                    "branch": "main",
                    "checked_out": False,
                    "commit": "",
                },
            ],
        },
    )
    listed = (await client.get(url(project, environment_id))).json()

    by_name = {one["name"]: one for one in listed}
    assert by_name["oca/web"]["state"] == "loaded"
    assert by_name["oca/web"]["private"] is False
    assert by_name["oca/web"]["repo_url"] == "git@github.com:oca/web.git"
    assert by_name["git-altamira/neomed"]["state"] == "missing"
    assert by_name["git-altamira/neomed"]["read_with"] == "token"


async def test_updating_moves_it_to_the_tip_of_its_branch(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    held = await SubmoduleModel.create(
        project_id=project.project_id,
        environment_id=environment_id,
        repo_url="https://github.com/oca/web",
        path="OCA/web",
        branch="18.0",
        commit_sha="0ld",
        state="loaded",
    )

    started = await client.post(url(project, environment_id, f"/{held.id}/update"))

    assert started.status_code == 202, started.text
    assert github.pointed == [("contoso/storefront", "main", {"OCA/web": "cafe1234cafe1234"}, "Update submodules: web")]
    deployed = next(args for _, kind, args in fake_transport.dispatches if kind == "git.pull")
    assert (started.json()["commit"], deployed["commit"]) == ("made", "made")
    assert "submodule.sync" not in [kind for _, kind, _ in fake_transport.dispatches]


async def test_removing_takes_it_out_and_keeps_its_key(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Another branch may still declare it; a read only key that opens nothing more is harmless."""
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    held = await SubmoduleModel.create(
        project_id=project.project_id,
        environment_id=environment_id,
        repo_url="https://github.com/contoso/odoo-pos",
        path="contoso/odoo-pos",
        state="loaded",
    )
    await RepoKeyModel.create(project_id=project.project_id, repo_url="https://github.com/contoso/odoo-pos")

    removed = await client.delete(url(project, environment_id, f"/{held.id}"))

    assert removed.status_code == 202, removed.text
    assert github.undeclared == [("contoso/storefront", "main", "contoso/odoo-pos")]
    assert await RepoKeyModel.filter(
        project_id=project.project_id, repo_url="https://github.com/contoso/odoo-pos"
    ).exists()


async def test_another_projects_environment_is_not_found(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    GitHub(monkeypatch)
    project, _ = await ready(factory, fake_transport)
    fake_transport.replies["query.environments"] = {"environments": []}

    answered = await client.get(url(project, str(uuid.uuid4())))

    assert answered.status_code == 404


async def test_branches_github_does_not_show_are_read_from_the_server(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """The fork of Odoo Enterprise: no branches from the API, so the server lists them with its key."""
    GitHub(monkeypatch)

    async def hidden(self, token, path):
        raise httpx.HTTPStatusError("not found", request=httpx.Request("GET", "x"), response=httpx.Response(404))

    monkeypatch.setattr(GitHubApiClient, "list_branches", hidden)
    monkeypatch.setattr(GitHubApiClient, "get_json", hidden)
    project, environment_id = await ready(factory, fake_transport)
    fake_transport.replies["repo.branches"] = {"branches": ["18.0", "17.0"], "head": "18.0", "readable": True}

    answered = await client.post(
        url(project, environment_id, "/branches"), json={"repo_url": "git@github.com:contoso/enterprise.git"}
    )

    assert answered.status_code == 200, answered.text
    assert answered.json()["branches"] == ["17.0", "18.0"]
    asked = next(args for _, kind, args in fake_transport.requests if kind == "repo.branches")
    assert asked["url"] == "git@github.com:contoso/enterprise.git"
    assert asked["token_repos"] == []


async def test_when_the_server_cannot_read_it_either_the_key_comes_back_to_be_pasted(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch)

    async def hidden(self, token, path, *rest):
        raise httpx.HTTPStatusError("not found", request=httpx.Request("GET", "x"), response=httpx.Response(404))

    monkeypatch.setattr(GitHubApiClient, "list_branches", hidden)
    monkeypatch.setattr(GitHubApiClient, "get_json", hidden)
    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", hidden)
    project, environment_id = await ready(factory, fake_transport)
    fake_transport.replies["repo.branches"] = {"branches": [], "readable": False, "detail": "Permission denied"}

    answered = await client.post(
        url(project, environment_id, "/branches"), json={"repo_url": "git@github.com:contoso/enterprise.git"}
    )

    assert answered.json()["branches"] == []
    assert answered.json()["public_key"] == "ssh-ed25519 AAAAPOS"
    assert github.installed == []


async def test_a_fork_github_hides_is_declared_with_the_commit_the_server_read(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """GitHub answers 403 about the fork, so the gitlink's commit comes from the server's
    `ls-remote`; writing to the project's repository is still the app's to do."""
    github = GitHub(monkeypatch, gitmodules="")

    async def forbidden(self, token, path, *rest):
        raise httpx.HTTPStatusError("forbidden", request=httpx.Request("GET", "x"), response=httpx.Response(403))

    monkeypatch.setattr(GitHubApiClient, "get_branch_sha", forbidden)
    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", forbidden)
    project, environment_id = await ready(factory, fake_transport)
    fake_transport.replies["repo.branches"] = {
        "branches": ["18.0"],
        "head": "18.0",
        "commits": {"18.0": "f0f0f0f0"},
        "readable": True,
    }
    checked = await client.post(
        url(project, environment_id, "/branches"), json={"repo_url": "git@github.com:contoso/enterprise.git"}
    )
    assert checked.json()["key_installed"] is True, "pasted by hand, and the server reads with it"

    added = await client.post(
        url(project, environment_id),
        json={"repo_url": "git@github.com:contoso/enterprise.git", "branch": "18.0"},
    )

    assert added.status_code == 202, added.text
    [(repo, _branch, path, address, sha, _content)] = github.declared
    assert (repo, path, address, sha) == (
        "contoso/storefront",
        "contoso/enterprise",
        "git@github.com:contoso/enterprise.git",
        "f0f0f0f0",
    )


async def test_a_key_pasted_by_hand_counts_as_installed_once_the_server_reads_with_it(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    GitHub(monkeypatch)

    async def forbidden(self, token, path, *rest):
        raise httpx.HTTPStatusError("forbidden", request=httpx.Request("GET", "x"), response=httpx.Response(403))

    monkeypatch.setattr(GitHubApiClient, "add_deploy_key", forbidden)
    project, environment_id = await ready(factory, fake_transport)
    fake_transport.replies["repo.branches"] = {"branches": ["18.0"], "commits": {"18.0": "f0"}, "readable": True}
    fork = {"repo_url": "git@github.com:contoso/enterprise.git"}

    refused = (await client.post(url(project, environment_id, "/install-key"), json=fork)).json()
    branches = (await client.post(url(project, environment_id, "/branches"), json=fork)).json()

    assert refused["key_installed"] is False, "GitHub refused the app"
    assert branches["public_key"] == "ssh-ed25519 AAAAPOS"
    assert branches["key_title"] == f"dooservice-{project.project_name}-deploy"
    assert branches["key_installed"] is True, "the server read its branches with it: somebody pasted it"


async def test_looking_at_a_repository_installs_nothing_and_adding_waits_for_its_key(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Opening a repository by mistake must not leave a key behind on GitHub."""
    github = GitHub(monkeypatch, gitmodules="")
    project, environment_id = await ready(factory, fake_transport)
    fake_transport.replies["repo.branches"] = {"branches": [], "readable": False, "detail": "Permission denied"}
    pos = {"repo_url": "git@github.com:contoso/odoo-pos.git"}

    looked = (await client.post(url(project, environment_id, "/branches"), json=pos)).json()
    refused = await client.post(url(project, environment_id), json={**pos, "branch": "main"})

    assert github.installed == []
    assert looked["public_key"] == "ssh-ed25519 AAAAPOS"
    assert looked["key_installed"] is False
    assert refused.status_code == 409
    assert refused.json()["code"] == "deploy_key_missing"
    assert github.declared == []


async def test_a_key_taken_off_github_is_shown_as_pending_again(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Installed by the app once, then deleted on GitHub by hand: asked, not remembered."""
    github = GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    pos = {"repo_url": "git@github.com:contoso/odoo-pos.git"}
    installed = (await client.post(url(project, environment_id, "/install-key"), json=pos)).json()
    github.installed.clear()

    looked = (await client.post(url(project, environment_id, "/branches"), json=pos)).json()

    assert installed["key_installed"] is True
    assert looked["key_installed"] is False


async def test_the_projects_own_repository_gets_no_key_of_its_own_and_is_no_submodule(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """Read with the project's key: one of its own would win and break every clone."""
    GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    own = {"repo_url": "git@github.com:contoso/storefront.git"}
    fake_transport.replies["repo.branches"] = {"branches": ["main"], "readable": True}

    looked = (await client.post(url(project, environment_id, "/branches"), json=own)).json()
    refused = await client.post(url(project, environment_id), json={**own, "branch": "main"})

    assert looked["public_key"] == ""
    assert not [args for _, kind, args in fake_transport.requests if kind == "submodule_key.setup"]
    assert refused.status_code == 409
    assert refused.json()["code"] == "addon_is_the_project"


async def test_a_stray_key_of_the_projects_repository_is_taken_off_the_server(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    await RepoKeyModel.create(
        project_id=project.project_id, repo_url="https://github.com/contoso/storefront", public_key="ssh-ed25519 STRAY"
    )
    fake_transport.replies["submodule_key.delete"] = {"deleted": True}

    started = await client.post(url(project, environment_id, "/sync"))

    assert started.status_code == 202
    deleted = [args for _, kind, args in fake_transport.requests if kind == "submodule_key.delete"]
    assert deleted == [{"project_name": project.project_name, "repo_url": "git@github.com:contoso/storefront.git"}]
    assert not await RepoKeyModel.filter(repo_url="https://github.com/contoso/storefront").exists()
    assert last_sync(fake_transport)["fetch_repository"] is True, "synchronizing brings the project's repository first"


async def test_a_developer_cannot_reach_a_new_repository_with_the_owners_account(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    """The connected account is the owner's: a developer works with the repositories the
    project already has, and cannot browse, search or key the owner's other ones."""
    GitHub(monkeypatch)
    project, environment_id = await ready(factory, fake_transport)
    developer = await factory.user("dev@example.com")
    await factory.org_members.add(project.org_id, developer.id, OrgRole.DEVELOPER)
    await factory.sign_in(developer)

    refused = await client.post(
        url(project, environment_id, "/branches"), json={"repo_url": "git@github.com:contoso/private.git"}
    )
    searched = await client.get(url(project, environment_id, "/candidates"), params={"query": "private"})

    assert refused.json()["code"] == "new_repository_needs_admin"
    assert searched.json() == []
