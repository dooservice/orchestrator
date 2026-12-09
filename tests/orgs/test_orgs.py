from __future__ import annotations

from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.orgs.models import OrganizationModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMailer


async def test_listing_creates_the_personal_org_once(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("solo@example.com")

    first = await client.get("/api/v2/orgs")
    assert first.status_code == 200
    assert [entry["personal"] for entry in first.json()] == [True]
    assert first.json()[0]["role"] == "owner"

    second = await client.get("/api/v2/orgs")
    assert [entry["id"] for entry in second.json()] == [entry["id"] for entry in first.json()]
    assert await OrganizationModel.filter(personal=True).count() == 1


async def test_create_team_org_and_invite_somebody(client: AsyncClient, factory: Factory, mailer: FakeMailer) -> None:
    await factory.signed_in_user("owner@example.com")

    created = await client.post("/api/v2/orgs", json={"name": "Acme Ltd"})
    assert created.status_code == 201
    assert created.json()["slug"] == "acme-ltd"
    org_id = created.json()["id"]

    invited = await client.post(f"/api/v2/orgs/{org_id}/invitations", json={"email": "dev@example.com"})
    assert invited.status_code == 201

    pending = await client.get(f"/api/v2/orgs/{org_id}/invitations")
    assert [(entry["email"], entry["role"], entry["status"]) for entry in pending.json()] == [
        ("dev@example.com", "viewer", "pending")
    ]


async def test_slug_collisions_get_a_suffix(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("owner@example.com")

    first = await client.post("/api/v2/orgs", json={"name": "Acme"})
    second = await client.post("/api/v2/orgs", json={"name": "Acme"})
    assert first.json()["slug"] == "acme"
    assert second.json()["slug"].startswith("acme-")
    assert second.json()["slug"] != "acme"


async def test_non_member_cannot_see_an_org(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    await factory.signed_in_user("outsider@example.com")

    response = await client.get(f"/api/v2/orgs/{organization.id}")
    assert response.status_code == 404
    assert response.json()["code"] == "org_not_found"


async def test_plain_member_cannot_invite(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    member = await factory.signed_in_user("member@example.com")
    await factory.org_members.add(organization.id, member.id, role=OrgRole.VIEWER)
    await factory.user("dev@example.com")

    response = await client.post(
        f"/api/v2/orgs/{organization.id}/invitations", json={"email": "dev@example.com", "role": "viewer"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "org_permission_denied"


async def test_the_last_owner_cannot_be_removed(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)

    response = await client.delete(f"/api/v2/orgs/{organization.id}/members/{owner.id}")
    assert response.status_code == 409
    assert response.json()["code"] == "last_org_owner"


async def test_personal_org_refuses_members_and_deletion(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("solo@example.com")
    personal = await factory.personal_org(owner)
    await factory.user("dev@example.com")

    invited = await client.post(
        f"/api/v2/orgs/{personal.id}/invitations", json={"email": "dev@example.com", "role": "viewer"}
    )
    assert invited.status_code == 409
    assert invited.json()["code"] == "personal_org"

    deleted = await client.delete(f"/api/v2/orgs/{personal.id}")
    assert deleted.status_code == 409
    assert deleted.json()["code"] == "personal_org"


async def test_org_with_a_dedicated_agent_cannot_be_deleted(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    await factory.agent(ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)

    response = await client.delete(f"/api/v2/orgs/{organization.id}")
    assert response.status_code == 409
    assert response.json()["code"] == "org_has_resources"


async def test_empty_org_is_deletable(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)

    response = await client.delete(f"/api/v2/orgs/{organization.id}")
    assert response.status_code == 200
    assert await OrganizationModel.get_or_none(id=organization.id) is None


async def test_members_are_listed_as_people_not_ids(client: AsyncClient, factory: Factory) -> None:
    """A membership list is read by someone deciding whether a person should still
    be on it, and a UUID does not answer that."""
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)

    response = await client.get(f"/api/v2/orgs/{organization.id}/members")

    assert response.status_code == 200
    [entry] = response.json()
    assert entry["email"] == "owner@example.com"
    assert entry["role"] == "owner"


async def test_an_admin_cannot_make_an_owner_or_touch_one(client: AsyncClient, factory: Factory) -> None:
    """An admin made themselves owner and removed the founder in two requests. An admin
    manages developers and viewers; owners and admins are an owner's to manage."""
    founder = await factory.user("founder@example.com")
    org = await factory.org(founder)
    admin = await factory.signed_in_user("admin@example.com")
    await factory.org_member(org, admin, OrgRole.ADMIN)
    developer = await factory.user("dev@example.com")
    await factory.org_member(org, developer, OrgRole.DEVELOPER)
    base = f"/api/v2/orgs/{org.id}/members"

    promoted = await client.put(f"{base}/{admin.id}", json={"role": "owner"})
    removed = await client.delete(f"{base}/{founder.id}")
    made_owner = await client.put(f"{base}/{developer.id}", json={"role": "owner"})
    invited_owner = await client.post(
        f"/api/v2/orgs/{org.id}/invitations", json={"email": "friend@example.com", "role": "owner"}
    )
    made_viewer = await client.put(f"{base}/{developer.id}", json={"role": "viewer"})

    assert promoted.status_code in (403, 409)
    assert removed.status_code == 403
    assert made_owner.status_code == 403
    assert invited_owner.status_code == 403
    assert made_viewer.status_code == 200, "what an admin is for"
