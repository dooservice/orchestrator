"""Updating submodules from the dashboard: one commit, one deployment, and nothing while one runs.

The general button moves every submodule to the tip of its branch and the one in a row its
own. Nothing new means no commit and no deployment, and a push of the commit already sent
is not deployed twice.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient

from dooservice_orchestrator.modules.addons.models import SubmoduleModel
from dooservice_orchestrator.modules.github.config import GitHubConfig
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from ..github.test_github import WEBHOOK_SECRET, push_body, signed_headers
from .test_submodules import GitHub, ready, url

TIP = "cafe1234cafe1234"
DECLARED = "".join(
    f'[submodule "{path}"]\n\tpath = {path}\n\turl = git@github.com:{path}.git\n\tbranch = 18.0\n'
    for path in ("OCA/web", "OCA/pos")
)


async def held(project, environment_id: str, path: str, commit: str = "0ld") -> SubmoduleModel:
    return await SubmoduleModel.create(
        project_id=project.project_id,
        environment_id=environment_id,
        repo_url=f"https://github.com/{path}",
        path=path,
        branch="18.0",
        commit_sha=commit,
        state="loaded",
    )


def deploys(transport: FakeTransport) -> list[dict]:
    return [args for _, kind, args in transport.dispatches if kind == "git.pull"]


async def test_updating_all_moves_every_one_in_a_single_commit(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch, DECLARED)
    project, environment_id = await ready(factory, fake_transport)
    await held(project, environment_id, "OCA/web")
    await held(project, environment_id, "OCA/pos")

    plan = (await client.get(url(project, environment_id, "/updates"))).json()
    started = (await client.post(url(project, environment_id, "/update"))).json()

    assert {change["path"] for change in plan["changes"]} == {"OCA/web", "OCA/pos"}
    assert [moves for _, _, moves, _ in github.pointed] == [{"OCA/web": TIP, "OCA/pos": TIP}]
    assert [args["commit"] for args in deploys(fake_transport)] == ["made"]
    assert started["job_id"]


async def test_nothing_new_makes_no_commit_and_no_deployment(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch, DECLARED)
    project, environment_id = await ready(factory, fake_transport)
    await held(project, environment_id, "OCA/web", commit=TIP)
    github.links["OCA/web"] = TIP
    github.gitmodules = DECLARED.split('[submodule "OCA/pos"]')[0]

    started = (await client.post(url(project, environment_id, "/update"))).json()

    assert (started["job_id"], github.pointed, deploys(fake_transport)) == ("", [], [])


async def test_behind_its_branch_it_deploys_without_a_commit(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    github = GitHub(monkeypatch, DECLARED)
    project, environment_id = await ready(factory, fake_transport)
    await held(project, environment_id, "OCA/web")
    github.links["OCA/web"] = TIP

    await client.post(url(project, environment_id, "/update"))

    assert github.pointed == []
    assert [args["commit"] for args in deploys(fake_transport)] == [TIP]


async def test_nothing_starts_while_a_deployment_runs(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    GitHub(monkeypatch, DECLARED)
    project, environment_id = await ready(factory, fake_transport)
    await held(project, environment_id, "OCA/web")
    running = uuid.uuid4()
    await JobRepository().record(running, project.agent_id, None, "git.pull", environment_id)

    refused = await client.post(url(project, environment_id, "/update"))
    activity = (await client.get(url(project, environment_id, "/activity"))).json()
    synced = await client.post(url(project, environment_id, "/sync"))

    assert (refused.status_code, refused.json()["code"]) == (409, "deploy_in_progress")
    assert synced.json()["code"] == "deploy_in_progress"
    assert activity["job_id"] == str(running)


async def test_the_push_of_the_commit_already_sent_is_not_deployed_twice(
    client: AsyncClient, harness, factory: Factory, fake_transport: FakeTransport, monkeypatch
) -> None:
    harness.config.section(GitHubConfig).webhook_secret = WEBHOOK_SECRET
    GitHub(monkeypatch, DECLARED)
    project, environment_id = await ready(factory, fake_transport)
    await held(project, environment_id, "OCA/web")
    await client.post(url(project, environment_id, "/update"))

    body = push_body("contoso/storefront", "main", commit="made")
    await client.post("/webhooks/github", content=body, headers=signed_headers(body))

    assert await JobModel.filter(kind="git.pull", environment_id=environment_id).count() == 1
