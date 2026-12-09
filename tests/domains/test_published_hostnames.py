"""What the platform published, and whether it still tells the truth.

Every test here is a hole that was open in 15.10.0, when the orchestrator took over
DNS without keeping any record of what it had written. Each one was invisible in the
code — nothing failed, a name simply never appeared or never moved — so each gets a
test that fails loudly instead.
"""

from __future__ import annotations

import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.domains.config import PlatformDnsConfig, PlatformDomainConfig
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.models import PublishedHostnameModel
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.domains.service import PlatformDomains
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport, FakeUsage

from .conftest import FakeDnsManager, heartbeat_from

BASE = "clientes.example.com"


def domains_for(base_domain: str = BASE) -> tuple[PlatformDomains, FakeDnsManager]:
    dns = FakeDnsManager()
    config = PlatformDomainConfig(
        base_domain=base_domain,
        acme_email="ops@example.com",
        dns=PlatformDnsConfig(provider="cloudflare_token", cloudflare_api_token="token"),
    )
    return PlatformDomains(config, dns), dns


async def test_publishing_the_same_name_twice_calls_the_provider_once(app: FastAPI) -> None:
    """The heartbeat calls this every thirty seconds, per server, forever. Without the
    row to compare against, that is an API call every thirty seconds."""
    domains, dns = domains_for()
    agent_pk = uuid.uuid4()

    first = await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)

    assert first == f"vps-1.{BASE}"
    assert dns.written == [(f"vps-1.{BASE}", "203.0.113.10")]


async def test_a_new_address_is_published_and_the_row_follows(app: FastAPI) -> None:
    domains, dns = domains_for()

    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1")
    await domains.publish("vps-1", "198.51.100.7", HostnameOwner.AGENT, "vps-1")

    assert dns.written[-1] == (f"vps-1.{BASE}", "198.51.100.7")
    row = await PublishedHostnameModel.get(owner_kind="agent", owner_id="vps-1")
    assert row.target == "198.51.100.7"


async def test_a_renamed_hostname_leaves_no_record_behind(app: FastAPI) -> None:
    """Otherwise the old name keeps answering for something that has moved out."""
    domains, dns = domains_for()

    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1")
    await domains.publish("compras", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1")

    assert dns.removed == [f"ventas.{BASE}"]
    assert await PublishedHostnameModel.filter(fqdn=f"ventas.{BASE}").count() == 0


async def test_a_server_takes_no_name_of_its_own(app: FastAPI) -> None:
    """It had one so that the screenshot service could answer on it. That service is
    gone, and a public name on every customer's machine for nobody goes with it."""
    domains, dns = domains_for()
    listener = HeartbeatListener(
        Ports.of(app).get(JobTransport), AgentRepository(), FakeUsage(), domains, room=AgentCapacity()
    )

    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()

    assert dns.written == []
    assert await PublishedHostnameModel.filter(owner_kind="agent").count() == 0


async def test_a_server_that_had_a_name_gives_it_back(app: FastAPI) -> None:
    """Whoever is upgrading already has the record in their zone, and nobody is going
    to remember to delete it by hand."""
    domains, dns = domains_for()
    listener = HeartbeatListener(
        Ports.of(app).get(JobTransport), AgentRepository(), FakeUsage(), domains, room=AgentCapacity()
    )
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1")

    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()

    assert dns.removed == [f"vps-1.{BASE}"]
    assert await PublishedHostnameModel.filter(owner_kind="agent").count() == 0


async def test_a_quiet_fleet_does_not_touch_the_dns_provider(app: FastAPI) -> None:
    domains, dns = domains_for()
    listener = HeartbeatListener(
        Ports.of(app).get(JobTransport), AgentRepository(), FakeUsage(), domains, room=AgentCapacity()
    )
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1")
    dns.written.clear()

    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()
    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()
    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()

    assert dns.written == []


async def test_a_moved_server_takes_everything_it_hosts_with_it(app: FastAPI) -> None:
    """A rebuilt VPS comes back on a different address. Its environments are still
    named the same and still resolve to a machine that no longer exists."""
    domains, dns = domains_for()
    listener = HeartbeatListener(
        Ports.of(app).get(JobTransport), AgentRepository(), FakeUsage(), domains, room=AgentCapacity()
    )
    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "203.0.113.10"))
    await listener.settled()
    agent = await AgentModel.get(agent_id="vps-1")
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1", agent_pk=agent.id)

    await AgentRepository().ensure_registered("vps-1")
    await listener.on_message(heartbeat_from("vps-1", "198.51.100.7"))
    await listener.settled()

    assert (f"ventas.{BASE}", "198.51.100.7") in dns.written


async def test_reconciling_moves_every_name_to_the_new_base_domain(app: FastAPI) -> None:
    """Telling the proxies is only half of it: Traefik starts asking for certificates
    under the new domain, and without this no record exists to answer the challenge."""
    domains, dns = domains_for()
    agent_pk = uuid.uuid4()
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1", agent_pk=agent_pk)

    domains.config.base_domain = "nuevo.example.com"
    outcome = await domains.reconcile({agent_pk: "203.0.113.10"})

    assert outcome.checked == 2
    assert sorted(outcome.republished) == ["ventas.nuevo.example.com", "vps-1.nuevo.example.com"]
    assert sorted(dns.removed) == [f"ventas.{BASE}", f"vps-1.{BASE}"]
    assert {row.fqdn for row in await PublishedHostnameModel.all()} == {
        "vps-1.nuevo.example.com",
        "ventas.nuevo.example.com",
    }


async def test_reconciling_a_settled_zone_changes_nothing(app: FastAPI) -> None:
    domains, dns = domains_for()
    agent_pk = uuid.uuid4()
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)
    dns.written.clear()

    outcome = await domains.reconcile({agent_pk: "203.0.113.10"})

    assert outcome.republished == []
    assert dns.written == []


async def test_an_unreachable_server_keeps_the_address_it_had(app: FastAPI) -> None:
    """ "We do not know where that server is" is not a reason to point its name at
    nothing."""
    domains, _ = domains_for()
    agent_pk = uuid.uuid4()
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)

    await domains.reconcile({})

    row = await PublishedHostnameModel.get(owner_kind="agent", owner_id="vps-1")
    assert row.target == "203.0.113.10"


async def test_retracting_takes_the_name_out_of_the_zone(app: FastAPI) -> None:
    domains, dns = domains_for()
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1")

    withdrawn = await domains.retract(HostnameOwner.ENVIRONMENT, "e1")

    assert withdrawn == f"ventas.{BASE}"
    assert dns.removed == [f"ventas.{BASE}"]
    assert await PublishedHostnameModel.all().count() == 0


async def test_deleting_a_project_takes_every_environment_name_with_it(app: FastAPI) -> None:
    """The agent deletes them all on one project.delete, and afterwards nothing could
    say what they were called."""
    domains, dns = domains_for()
    project_id = uuid.uuid4()
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1", project_id=project_id)
    await domains.publish(
        "ventas-development-0123", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e2", project_id=project_id
    )
    await domains.publish("otro", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e3", project_id=uuid.uuid4())

    await domains.retract_project(project_id)

    assert sorted(dns.removed) == [f"ventas-development-0123.{BASE}", f"ventas.{BASE}"]
    assert {row.owner_id for row in await PublishedHostnameModel.all()} == {"e3"}


async def test_deleting_a_server_takes_its_own_name_with_it(app: FastAPI) -> None:
    domains, dns = domains_for()
    agent_pk = uuid.uuid4()
    await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1", agent_pk=agent_pk)

    await domains.retract_agent(agent_pk)

    assert dns.removed == [f"vps-1.{BASE}"]
    assert await PublishedHostnameModel.all().count() == 0


async def test_a_dns_provider_that_is_down_does_not_fail_a_delete(app: FastAPI) -> None:
    """The environment is already gone and so is the row; failing here would leave the
    request an error after the destructive half already happened."""
    domains, dns = domains_for()
    await domains.publish("ventas", "203.0.113.10", HostnameOwner.ENVIRONMENT, "e1")
    dns.fail_removals = True

    assert await domains.retract(HostnameOwner.ENVIRONMENT, "e1") == f"ventas.{BASE}"
    assert await PublishedHostnameModel.all().count() == 0


async def test_without_a_platform_domain_nothing_is_published(app: FastAPI) -> None:
    domains, dns = domains_for(base_domain="")

    assert await domains.publish("vps-1", "203.0.113.10", HostnameOwner.AGENT, "vps-1") == ""
    assert dns.written == []
    assert await PublishedHostnameModel.all().count() == 0


async def test_creating_a_project_publishes_its_production_hostname(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    dns = FakeDnsManager()
    Ports.of(app).replace(
        PlatformDomainsPort, PlatformDomains(PlatformDomainConfig(base_domain=BASE, acme_email="ops@example.com"), dns)
    )
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id, server_ip="203.0.113.10")
    fake_transport.replies["project.create"] = {"project_id": str(uuid.uuid4()), "public_key": None}

    created = await client.post(
        "/api/v2/projects",
        json={
            "odoo_version": "19.0",
            "name": "ventas",
            "agent_pk": str(agent.id),
            "org_id": str(org.id),
            "admin_password": "a-long-password",
        },
    )
    assert created.status_code == 201

    assert dns.written == [(f"ventas.{BASE}", "203.0.113.10")]
    row = await PublishedHostnameModel.get(fqdn=f"ventas.{BASE}")
    assert row.label == "ventas"
    assert row.agent_pk == agent.id


async def test_the_agent_is_told_the_hostname_it_must_serve(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Derived once, here, and sent down. Deriving it on both sides is how a
    certificate gets requested for one name while the record exists for another."""
    Ports.of(app).replace(
        PlatformDomainsPort,
        PlatformDomains(PlatformDomainConfig(base_domain=BASE, acme_email="ops@example.com"), FakeDnsManager()),
    )
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id, server_ip="203.0.113.10")
    fake_transport.replies["project.create"] = {"project_id": str(uuid.uuid4()), "public_key": None}

    await client.post(
        "/api/v2/projects",
        json={
            "odoo_version": "19.0",
            "name": "ventas",
            "agent_pk": str(agent.id),
            "org_id": str(org.id),
            "admin_password": "a-long-password",
        },
    )

    provision = [call for call in fake_transport.dispatches if call[1] == "env.provision"][-1]
    assert provision[2]["primary_domain"] == f"ventas.{BASE}"
