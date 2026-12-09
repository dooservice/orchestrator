"""Which project names collide, now that the platform serves one domain.

A name is not the thing that has to be unique — the address is. There is one base
domain for the whole platform, so every project is a name directly under it and a
name taken anywhere is taken everywhere, across organizations included.

This used to be scoped per server, back when each one served a domain its own owner
had chosen and `ventas.zkteko.com` was a different address from `ventas.dooservice.sh`.
That freedom went with the domains: the orchestrator names every server now.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient

from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def create(client: AsyncClient, transport: FakeTransport, name: str, **overrides: object) -> int:
    transport.replies["project.create"] = {"project_id": str(uuid.uuid4()), "public_key": None}
    response = await client.post(
        "/api/v2/projects",
        json={"odoo_version": "19.0", "name": name, "admin_password": "a-long-password", **overrides},
    )
    return response.status_code


async def test_two_customers_cannot_share_a_name(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """One domain, so the second `ventas` would answer on an address the first holds."""
    first = await factory.signed_in_user("first@example.com")
    first_org = await factory.org(first, name="first")
    first_agent = await factory.agent(region="eu", owner_org_id=first_org.id)
    assert await create(client, fake_transport, "ventas", agent_pk=str(first_agent.id), org_id=str(first_org.id)) == 201

    second = await factory.signed_in_user("second@example.com")
    second_org = await factory.org(second, name="second")
    second_agent = await factory.agent(region="eu", name="theirs", owner_org_id=second_org.id)
    assert (
        await create(client, fake_transport, "ventas", agent_pk=str(second_agent.id), org_id=str(second_org.id)) == 409
    )


async def test_a_different_server_does_not_free_a_taken_name(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Bringing your own machine no longer gives you your own namespace.

    Both servers answer under the platform's domain, so both would be serving
    `ventas.<base_domain>` — which server the traffic reaches is not the question.
    """
    other = await factory.signed_in_user("other@example.com")
    other_org = await factory.org(other, name="other")
    theirs = await factory.agent(region="eu", owner_org_id=other_org.id)
    assert await create(client, fake_transport, "ventas", agent_pk=str(theirs.id), org_id=str(other_org.id)) == 201

    user = await factory.signed_in_user("owner@example.com")
    org = await factory.org(user, name="zkteko")
    own = await factory.agent(region="eu", name="own", owner_org_id=org.id)

    assert await create(client, fake_transport, "ventas", agent_pk=str(own.id), org_id=str(org.id)) == 409


async def test_one_customer_cannot_reuse_a_name_on_their_own_server(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    user = await factory.signed_in_user("owner@example.com")
    org = await factory.org(user, name="zkteko")
    own = await factory.agent(region="eu", owner_org_id=org.id)
    placed = {"agent_pk": str(own.id), "org_id": str(org.id)}

    assert await create(client, fake_transport, "ventas", **placed) == 201
    assert await create(client, fake_transport, "ventas", **placed) == 409


async def test_the_name_is_checked_again_when_the_project_is_created(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The availability endpoint answers a question asked earlier. Two requests racing
    on one name would otherwise both win and leave two projects on one address."""
    user = await factory.signed_in_user("owner@example.com")
    org = await factory.org(user)
    own = await factory.agent(region="eu", owner_org_id=org.id)
    placed = {"agent_pk": str(own.id), "org_id": str(own.owner_org_id or org.id)}

    assert await create(client, fake_transport, "ventas", **placed) == 201
    assert await create(client, fake_transport, "ventas", **placed) == 409


async def test_availability_does_not_depend_on_the_server(
    client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """One domain, one answer. Naming a server no longer changes it — the parameter
    is still accepted so existing callers keep working, and makes no difference."""
    other = await factory.signed_in_user("other@example.com")
    other_org = await factory.org(other, name="other")
    theirs = await factory.agent(region="eu", owner_org_id=other_org.id)
    await create(client, fake_transport, "ventas", agent_pk=str(theirs.id), org_id=str(other_org.id))

    user = await factory.signed_in_user("owner@example.com")
    org = await factory.org(user, name="zkteko")
    own = await factory.agent(region="eu", name="own", owner_org_id=org.id)

    anywhere = await client.get(
        "/api/v2/projects/name-availability",
        params={"name": "ventas", "org_id": str(org.id)},
    )
    assert anywhere.json()["available"] is False

    on_their_server = await client.get(
        "/api/v2/projects/name-availability",
        params={"name": "ventas", "agent_pk": str(own.id), "org_id": str(org.id)},
    )
    assert on_their_server.json()["available"] is False
