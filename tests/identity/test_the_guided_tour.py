"""The tours are shown until somebody stops them, and stopping one is per person."""

from __future__ import annotations

from pathlib import Path
import re

from fastapi import FastAPI
from httpx import AsyncClient
import pytest

from dooservice_orchestrator.testing.factories import Factory


async def test_each_tour_is_on_until_it_is_stopped(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("nueva@example.com")

    before = await client.get("/api/v2/users/me")
    stopped = await client.post("/api/v2/users/me/tours/platform/finish")
    after = await client.get("/api/v2/users/me")

    assert before.json()["finished_tours"] == []
    assert stopped.json()["finished_tours"] == ["platform"]
    assert after.json()["finished_tours"] == ["platform"]


async def test_stopping_one_tour_leaves_the_other_running(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    """Somebody who finished the platform tour with no project to be shown still has
    the inside of one to see."""
    await factory.signed_in_user("otra@example.com")

    await client.post("/api/v2/users/me/tours/platform/finish")
    answer = await client.get("/api/v2/users/me")

    assert answer.json()["finished_tours"] == ["platform"]


async def test_the_project_tour_stops_on_its_own(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("tercera@example.com")

    stopped = await client.post("/api/v2/users/me/tours/project/finish")

    assert stopped.json()["finished_tours"] == ["project"]


async def test_every_screen_has_its_own_walk(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    """Four walks, four decisions: stopping the one about servers says nothing about
    the one about projects."""
    await factory.signed_in_user("quinta@example.com")

    await client.post("/api/v2/users/me/tours/servers/finish")
    await client.post("/api/v2/users/me/tours/projects/finish")
    answer = await client.get("/api/v2/users/me")

    assert answer.json()["finished_tours"] == ["projects", "servers"]


async def test_stopping_it_twice_changes_nothing(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    """Whoever presses it twice is not asking for a different answer, and the date it
    was first stopped on is worth keeping."""
    await factory.signed_in_user("cuarta@example.com")

    first = await client.post("/api/v2/users/me/tours/platform/finish")
    second = await client.post("/api/v2/users/me/tours/platform/finish")

    assert first.json()["finished_tours"] == ["platform"]
    assert second.json()["finished_tours"] == ["platform"]


async def test_every_tour_the_panel_walks_can_be_finished(client: AsyncClient, factory: Factory) -> None:
    """The panel's walks are named in `tours.ts`; one this side does not know could never be
    finished, and came back on every visit — which is what the server page's walk did."""
    tours_ts = Path(__file__).resolve().parents[3] / "app-dooservice" / "src" / "modules" / "tour" / "tours.ts"
    if not tours_ts.exists():
        pytest.skip("the panel is not checked out beside the orchestrator")
    declared = re.search(r"export type TourName = ([^\n]+)", tours_ts.read_text())
    assert declared is not None
    names = re.findall(r"'([a-z]+)'", declared.group(1))
    await factory.signed_in_user("walker@example.com")

    for name in names:
        finished = await client.post(f"/api/v2/users/me/tours/{name}/finish")
        assert finished.status_code == 200, f"{name}: {finished.text}"
