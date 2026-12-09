from __future__ import annotations

from datetime import UTC, datetime, timedelta
import os
import uuid

from dooservice_transport.credentials import CredentialsFile
from fastapi import FastAPI
from httpx import AsyncClient
import nkeys

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.models import AgentEnrollmentTokenModel, AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.testing.factories import AGENT_NATS_KEY, Factory


async def issue_token(client: AsyncClient, org_id: str) -> str:
    response = await client.post(f"/api/v2/orgs/{org_id}/agent-tokens", json={"label": "vps-madrid"})
    assert response.status_code == 201
    return response.json()["token"]


async def test_enrolling_claims_the_agent_for_the_org(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))

    response = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )
    assert response.status_code == 200
    assert response.json()["org_id"] == str(organization.id)

    model = await AgentModel.get(agent_id="vps-1")
    assert model.ownership == AgentOwnership.DEDICATED
    assert model.owner_org_id == organization.id


async def test_the_plaintext_token_is_never_stored(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))

    stored = await AgentEnrollmentTokenModel.get(org_id=organization.id)
    assert token not in stored.token_hash
    assert len(stored.token_hash) == 64

    listed = await client.get(f"/api/v2/orgs/{organization.id}/agent-tokens")
    assert listed.status_code == 200
    assert "token" not in listed.json()[0]


async def test_a_token_works_only_once(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))

    first = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )
    assert first.status_code == 200

    replayed = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-2", "public_key": AGENT_NATS_KEY}
    )
    assert replayed.status_code == 401
    assert replayed.json()["code"] == "enrollment_token_invalid"
    assert await AgentModel.get_or_none(agent_id="vps-2") is None


async def test_expired_and_unknown_tokens_are_indistinguishable(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))
    await AgentEnrollmentTokenModel.filter(org_id=organization.id).update(
        expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )

    expired = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )
    unknown = await client.post(
        "/api/v2/agents/enroll", json={"token": "not-a-token", "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )
    assert expired.status_code == unknown.status_code == 401
    assert expired.json()["code"] == unknown.json()["code"] == "enrollment_token_invalid"


async def test_an_agent_owned_elsewhere_is_refused(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))
    await factory.agent(name="taken", owner_org_id=uuid.uuid4())
    theirs = await AgentModel.get(name="taken")
    owner_before = theirs.owner_org_id

    response = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": theirs.agent_id, "public_key": AGENT_NATS_KEY}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "agent_already_owned"
    assert (await AgentModel.get(id=theirs.id)).owner_org_id == owner_before


async def test_a_revoked_token_stops_working(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))
    stored = await AgentEnrollmentTokenModel.get(org_id=organization.id)

    revoked = await client.delete(f"/api/v2/orgs/{organization.id}/agent-tokens/{stored.id}")
    assert revoked.status_code == 200

    response = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )
    assert response.status_code == 401


async def test_only_org_admins_issue_tokens(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    await factory.signed_in_user("outsider@example.com")

    response = await client.post(f"/api/v2/orgs/{organization.id}/agent-tokens", json={"label": "sneaky"})
    assert response.status_code == 404
    assert response.json()["code"] == "org_not_found"


async def test_a_server_that_says_it_is_private_is_filed_as_private(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    """The installer is the only place that knows what network the machine is on, and
    a server filed as public answers nowhere for its instances."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    issued = await client.post(f"/api/v2/orgs/{org.id}/agent-tokens", json={"label": "portatil"})

    answer = await client.post(
        "/api/v2/agents/enroll",
        json={
            "token": issued.json()["token"],
            "agent_id": "portatil-de-ana",
            "public_key": AGENT_NATS_KEY,
            "private": True,
        },
    )

    assert answer.status_code == 200
    row = await AgentModel.get(agent_id="portatil-de-ana")
    assert row.network == "private"


async def test_an_agent_id_that_is_not_a_dns_label_is_refused(client: AsyncClient, factory: Factory) -> None:
    """The id goes into NATS permissions, where `*` and `>` match other agents, and into
    the server's domain, where a dot means another level."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)

    refused = [
        await client.post(
            "/api/v2/agents/enroll",
            json={"token": await issue_token(client, str(org.id)), "agent_id": bad, "public_key": AGENT_NATS_KEY},
        )
        for bad in ("*", "vps.example.com", "VPS-1", "a>b", "-vps", "x" * 64)
    ]

    assert {answer.status_code for answer in refused} == {422}


async def test_a_server_with_its_own_key_is_handed_a_jwt_for_it_and_no_seed(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))
    public_key = nkeys.from_seed(nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_USER)).public_key.decode()

    answer = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": public_key}
    )

    assert answer.status_code == 200
    assert answer.json()["nats_creds"] is None
    assert CredentialsFile.claims_of(answer.json()["nats_jwt"])["sub"] == public_key
    assert (await AgentModel.get(agent_id="vps-1")).nats_public_key == public_key


async def test_a_key_that_is_not_a_nats_user_key_is_refused(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    token = await issue_token(client, str(organization.id))

    answer = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": "UNOTAKEY"}
    )

    assert answer.status_code == 422


async def test_a_removed_servers_name_is_not_taken_again_while_its_identity_may_work(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    first = await client.post(
        "/api/v2/agents/enroll",
        json={
            "token": await issue_token(client, str(organization.id)),
            "agent_id": "vps-1",
            "public_key": AGENT_NATS_KEY,
        },
    )
    await AgentRepository().delete(uuid.UUID(first.json()["agent_pk"]))

    again = await client.post(
        "/api/v2/agents/enroll",
        json={
            "token": await issue_token(client, str(organization.id)),
            "agent_id": "vps-1",
            "public_key": AGENT_NATS_KEY,
        },
    )

    assert again.status_code == 403
    assert again.json()["code"] == "agent_id_retired"
