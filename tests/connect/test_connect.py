"""«Connect» signs a link to an environment's address for you, by your email, once, for a minute.

The link's signature holds with the public key every Odoo gets; a developer cannot connect
to production, a server whose agent cannot take links offers none, each connection is
recorded here, and the address is the one this orchestrator published, whatever the agent
says.
"""

from __future__ import annotations

import base64
import json
import time
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.connect.keys import ConnectKeys
from dooservice_orchestrator.modules.connect.models import ConnectionModel
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.models import PublishedHostnameModel
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability

HOST = "acme.dooservice.sh"


class Connected:
    def __init__(self, client, fake_transport: FakeTransport) -> None:
        self.client = client
        self.fake_transport = fake_transport

    async def make(self, factory: Factory, mode: str = "development", role: OrgRole | None = None, able: bool = True):
        owner = await factory.user("owner@example.com") if role else await factory.signed_in_user("owner@example.com")
        org = await factory.org(owner)
        if role:
            member = await factory.signed_in_user("dev@example.com")
            await factory.org_member(org, member, role)
        agent = await factory.agent(owner_org_id=org.id)
        if able:
            await AgentModel.filter(id=agent.id).update(announced_capabilities=str(AgentCapability.CONNECT))
        self.project = await factory.project(owner, agent, name="acme", org_id=org.id)
        self.environment_id = "3f8a690e-6cd1-4596-8e20-9eae3a8847c9"
        self.fake_transport.replies["query.environments"] = {
            "environments": [{"id": self.environment_id, "mode": mode, "config": {"primary_domain": HOST}}]
        }
        await PublishedHostnameModel.create(
            label="acme",
            fqdn=HOST,
            owner_kind=str(HostnameOwner.ENVIRONMENT),
            owner_id=self.environment_id,
            project_id=self.project.project_id,
            agent_pk=agent.id,
        )
        return self

    async def connect(self):
        path = f"/api/v2/projects/{self.project.project_id}/environments/{self.environment_id}/connect"
        return await self.client.post(path)


class Link:
    @staticmethod
    def claims(url: str, public_key: str) -> dict:
        token = parse_qs(urlparse(url).query)["token"][0]
        encoded, _, signature = token.partition(".")
        padded = signature + "=" * (-len(signature) % 4)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(
            base64.urlsafe_b64decode(padded), encoded.encode()
        )
        return json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))


async def test_the_link_is_for_this_address_and_this_person_and_holds(
    app: FastAPI, client, factory: Factory, fake_transport: FakeTransport
) -> None:
    connected = await Connected(client, fake_transport).make(factory)

    response = await connected.connect()

    assert response.status_code == 200, response.text
    url = response.json()["url"]
    assert url.startswith(f"https://{HOST}/_dooservice/connect?token=")
    public = (await client.get("/api/v2/connect/public-key")).json()["public_key"]
    assert public == Ports.of(app).get(ConnectKeys).public
    claims = Link.claims(url, public)
    assert (claims["host"], claims["email"]) == (HOST, "owner@example.com")
    assert 50 < claims["exp"] - time.time() <= 60
    recorded = await ConnectionModel.get(environment_id=connected.environment_id)
    assert (recorded.host, recorded.production) == (HOST, False)


async def test_every_link_is_another_one(client, factory: Factory, fake_transport: FakeTransport) -> None:
    connected = await Connected(client, fake_transport).make(factory)

    first, second = (await connected.connect()).json()["url"], (await connected.connect()).json()["url"]

    assert first != second


async def test_a_developer_connects_to_development_and_not_to_production(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    development = await Connected(client, fake_transport).make(factory, role=OrgRole.DEVELOPER)
    assert (await development.connect()).status_code == 200

    fake_transport.replies["query.environments"]["environments"][0]["mode"] = "production"
    refused = await development.connect()

    assert refused.json()["code"] == "connect_production_needs_admin"


async def test_a_server_that_cannot_take_links_offers_none(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    connected = await Connected(client, fake_transport).make(factory, able=False)

    assert (await connected.connect()).json()["code"] == "connect_unavailable"


async def test_the_address_is_the_published_one_whatever_the_agent_says(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    """An agent runs on a customer's machine: naming someone else's address must not get a
    link signed for it."""
    connected = await Connected(client, fake_transport).make(factory)
    fake_transport.replies["query.environments"]["environments"][0]["config"]["primary_domain"] = "victim.dooservice.sh"

    url = (await connected.connect()).json()["url"]

    assert url.startswith(f"https://{HOST}/")


async def test_an_environment_with_no_published_name_offers_no_link(
    client, factory: Factory, fake_transport: FakeTransport
) -> None:
    connected = await Connected(client, fake_transport).make(factory)
    await PublishedHostnameModel.filter(owner_id=connected.environment_id).delete()

    assert (await connected.connect()).json()["code"] == "connect_no_address"
