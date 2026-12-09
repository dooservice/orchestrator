"""When somebody was last here, as opposed to when they last signed in.

A session lasts thirty days, so the two answer different questions: registering once
in June and never returning looks exactly like using the platform every day since.
Only one of those is worth knowing, and it was the one not being recorded.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.identity.constants import LAST_SEEN_RESOLUTION_SECONDS
from dooservice_orchestrator.modules.identity.models import UserModel
from dooservice_orchestrator.modules.identity.sessions import SessionService
from dooservice_orchestrator.testing.factories import Factory


async def last_seen(email: str) -> datetime | None:
    return (await UserModel.get(email=email)).last_seen_at


async def test_using_the_platform_is_recorded(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    assert await last_seen(user.email) is None, "registering is not using"

    await client.get("/api/v2/projects", params={"org_id": str((await factory.personal_org(user)).id)})

    assert await last_seen(user.email) is not None


async def test_a_second_request_does_not_write_again(client, factory: Factory) -> None:
    """Every authenticated request would otherwise attempt a write, and almost all of
    them would change nothing. Nobody needs to know somebody was here forty seconds
    ago — the question is which week they were last around."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(user)
    await client.get("/api/v2/projects", params={"org_id": str(organization.id)})
    first = await last_seen(user.email)

    await client.get("/api/v2/projects", params={"org_id": str(organization.id)})

    assert await last_seen(user.email) == first


async def test_coming_back_later_is_recorded(client, app, factory: Factory) -> None:
    """The gate is a resolution, not a lock: past it, the next request writes."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.personal_org(user)
    await client.get("/api/v2/projects", params={"org_id": str(organization.id)})

    Ports.of(app).get(SessionService)._seen.clear()
    stale = datetime.now(UTC) - timedelta(seconds=LAST_SEEN_RESOLUTION_SECONDS + 60)
    await UserModel.filter(email=user.email).update(last_seen_at=stale)

    await client.get("/api/v2/projects", params={"org_id": str(organization.id)})

    seen = await last_seen(user.email)
    assert seen is not None
    assert seen > stale


async def test_the_members_list_says_who_is_still_around(client, factory: Factory) -> None:
    """Where it is useful: an organization looking at itself, and an operator asking
    whether anybody came back."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)

    response = await client.get(f"/api/v2/orgs/{organization.id}/members")

    assert response.status_code == 200
    assert response.json()[0]["last_seen_at"] is not None
