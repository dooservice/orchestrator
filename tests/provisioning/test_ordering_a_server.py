"""Ordering a machine from the panel, from the key to the agent that claims it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.models import AgentEnrollmentTokenModel
from dooservice_orchestrator.modules.provisioning.models import CloudCredentialModel, ProvisionedServerModel
from dooservice_orchestrator.testing.factories import Factory

from .conftest import FakeCloud

KEY = "hetzner-api-key-4321"


async def save_key(client: AsyncClient, org_id) -> None:
    await client.put(f"/api/v2/orgs/{org_id}/clouds/hetzner", json={"token": KEY, "label": "Hetzner"})


async def order(client: AsyncClient, org_id, name: str = "produccion"):
    return await client.post(
        f"/api/v2/orgs/{org_id}/cloud-servers",
        json={"cloud": "hetzner", "name": name, "region": "nbg1", "size": "cx22"},
    )


async def test_the_key_goes_in_and_never_comes_back(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)

    saved = await client.put(f"/api/v2/orgs/{org.id}/clouds/hetzner", json={"token": KEY, "label": "Hetzner"})
    shown = await client.get(f"/api/v2/orgs/{org.id}/clouds")

    assert saved.status_code == 200
    assert KEY not in saved.text
    assert KEY not in shown.text
    assert shown.json()["credentials"][0]["token_hint"] == "4321"
    row = await CloudCredentialModel.get(org_id=org.id, cloud="hetzner")
    assert row.token.startswith(TokenCipher.PREFIX)


async def test_the_machine_is_built_around_its_own_token(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    """What makes this server this organization's is the token in its boot script."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)

    answer = await order(client, org.id)

    assert answer.status_code == 201
    assert answer.json()["state"] == "creating"
    token = await AgentEnrollmentTokenModel.get(org_id=org.id)
    script = FakeCloud.created[0]["user_data"]
    assert "--token" in script
    assert "--orchestrator" in script
    assert token.token_hash not in script


async def test_the_boot_script_is_the_command_the_dashboard_gives(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    """Nothing the installer already does for itself.

    It detects the public address, takes its name from the hostname the provider set
    and writes its log where cloud-init keeps it; a boot script that did any of that
    again would be a second place to keep those decisions right.
    """
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)

    await order(client, org.id)

    script = FakeCloud.created[0]["user_data"]
    assert "--ip" not in script
    assert "--name" not in script
    assert "ipify" not in script
    assert "/var/log" not in script


async def test_the_name_is_reduced_to_something_a_machine_can_carry(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)

    answer = await order(client, org.id, "Producción Lima!")
    refused = await order(client, org.id, "  ")

    assert answer.json()["name"] == "produccion-lima"
    assert refused.status_code == 400


async def test_a_server_is_ready_only_once_its_agent_claims_it(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    """The provider reports a machine running long before the installer has finished,
    and a server nobody enrolled is not a server this platform can use."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)
    await order(client, org.id)

    FakeCloud.running = True
    installing = await client.get(f"/api/v2/orgs/{org.id}/cloud-servers")

    await AgentEnrollmentTokenModel.filter(org_id=org.id).update(used_at=datetime.now(UTC))
    ready = await client.get(f"/api/v2/orgs/{org.id}/cloud-servers")

    assert installing.json()[0]["state"] == "installing"
    assert installing.json()[0]["ip"] == "203.0.113.7"
    assert ready.json()[0]["state"] == "ready"


async def test_a_token_that_ran_out_means_the_install_never_happened(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)
    await order(client, org.id)

    await AgentEnrollmentTokenModel.filter(org_id=org.id).update(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    answer = await client.get(f"/api/v2/orgs/{org.id}/cloud-servers")

    assert answer.json()[0]["state"] == "failed"
    assert answer.json()[0]["detail"]


async def test_discarding_an_order_leaves_the_machine_alone(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    """The account is the customer's and so is the decision: what is dropped here is
    the order, not the server. Deleting it —and stopping the bill— happens in their
    provider's console."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)
    server_id = (await order(client, org.id)).json()["id"]

    answer = await client.delete(f"/api/v2/orgs/{org.id}/cloud-servers/{server_id}")

    assert answer.status_code == 200
    assert FakeCloud.destroyed == []
    assert await ProvisionedServerModel.filter(id=server_id).count() == 0


async def test_no_server_is_bought_that_could_not_phone_home(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud]
) -> None:
    """Without the address its agent connects to, the machine would install itself,
    reach nothing and still be charged for."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)

    answer = await order(client, org.id)

    assert answer.status_code == 503
    assert FakeCloud.created == []


async def test_the_whole_account_is_listed_and_ours_is_marked(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_cloud: type[FakeCloud], platform_reachable
) -> None:
    """The invoice they get covers every machine in that account, so the screen about
    it shows every machine — with a price from the catalogue and a mark on the ones
    that are already servers here."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    await save_key(client, org.id)

    answer = await client.get(f"/api/v2/orgs/{org.id}/clouds/hetzner/servers")

    listed = answer.json()[0]
    assert listed["name"] == "produccion"
    assert listed["monthly_price"] == 4.59
    assert listed["currency"] == "EUR"
    assert listed["enrolled"] is False
