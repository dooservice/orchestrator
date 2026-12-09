from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from dooservice_orchestrator.modules.orgs.invitation_models import OrgInvitationModel
from dooservice_orchestrator.modules.orgs.models import OrgMemberModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMailer


class InvitationLink:
    @staticmethod
    def token_in(mailer: FakeMailer) -> str:
        html = mailer.messages[-1][2]
        return html.split("/invitations/", maxsplit=1)[1].split('"', maxsplit=1)[0]


async def test_the_inviter_cannot_tell_whether_an_address_has_an_account(
    client: AsyncClient, factory: Factory, mailer: FakeMailer
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    await factory.user("known@example.com")
    base = f"/api/v2/orgs/{organization.id}/invitations"

    known = await client.post(base, json={"email": "known@example.com", "role": "developer"})
    unknown = await client.post(base, json={"email": "nobody@example.com", "role": "developer"})

    assert known.status_code == unknown.status_code == 201
    shape = {"id", "email", "created_at", "expires_at"}
    assert {k: v for k, v in known.json().items() if k not in shape} == {
        k: v for k, v in unknown.json().items() if k not in shape
    }
    assert [message[0] for message in mailer.messages] == ["known@example.com", "nobody@example.com"]


async def test_a_link_joins_once_and_only_the_invited_account(
    client: AsyncClient, factory: Factory, mailer: FakeMailer
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    await client.post(
        f"/api/v2/orgs/{organization.id}/invitations", json={"email": "dev@example.com", "role": "viewer"}
    )
    token = InvitationLink.token_in(mailer)

    await factory.signed_in_user("someone-else@example.com")
    wrong = await client.post("/api/v2/invitations/accept", json={"token": token})
    assert wrong.status_code == 403
    assert wrong.json()["code"] == "invitation_wrong_account"

    invitee = await factory.signed_in_user("dev@example.com")
    accepted = await client.post("/api/v2/invitations/accept", json={"token": token})
    again = await client.post("/api/v2/invitations/accept", json={"token": token})

    assert accepted.status_code == 200
    assert accepted.json()["id"] == str(organization.id)
    assert (await OrgMemberModel.get(org_id=organization.id, user_id=invitee.id)).role == "viewer"
    assert again.status_code == 409
    assert again.json()["code"] == "invitation_used"


async def test_an_expired_or_resent_link_no_longer_works(
    client: AsyncClient, factory: Factory, mailer: FakeMailer
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    base = f"/api/v2/orgs/{organization.id}/invitations"
    sent = await client.post(base, json={"email": "dev@example.com", "role": "viewer"})
    first = InvitationLink.token_in(mailer)
    await client.post(f"{base}/{sent.json()['id']}/resend")
    second = InvitationLink.token_in(mailer)
    await OrgInvitationModel.filter(id=sent.json()["id"]).update(expires_at=datetime.now(UTC) - timedelta(minutes=1))

    stale = await client.post("/api/v2/invitations/preview", json={"token": first})
    preview = await client.post("/api/v2/invitations/preview", json={"token": second})
    await factory.signed_in_user("dev@example.com")
    accepted = await client.post("/api/v2/invitations/accept", json={"token": second})

    assert stale.status_code == 404
    assert preview.json()["status"] == "expired"
    assert accepted.status_code == 409
    assert accepted.json()["code"] == "invitation_expired"
