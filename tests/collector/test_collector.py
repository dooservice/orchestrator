"""«Clean now» and the hourly rounds: the server takes away its own leftovers, and the names
of environments it no longer has are withdrawn — never a temporary copy's, and never most of
a server's at once."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.collector.orphans import OrphanNames
from dooservice_orchestrator.modules.collector.service import CollectorService
from dooservice_orchestrator.modules.domains.config import PlatformDomainConfig
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.models import PublishedHostnameModel
from dooservice_orchestrator.modules.domains.service import PlatformDomains
from dooservice_orchestrator.modules.environments.temporary import TemporaryEnvironmentModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import AgentCapability

from ..domains.conftest import FakeDnsManager

LIVE, GONE, COPY = (str(uuid.uuid4()) for _ in range(3))
OLD = datetime.now(UTC) - timedelta(days=2)


async def server(factory: Factory, capabilities: str = str(AgentCapability.COLLECTOR)):
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(ownership=AgentOwnership.DEDICATED, owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(announced_capabilities=capabilities)
    return agent, owner


def with_a_zone(app: FastAPI) -> FakeDnsManager:
    dns = FakeDnsManager()
    domains = PlatformDomains(PlatformDomainConfig(base_domain="dooservice.sh", acme_email="ops@example.com"), dns)
    ports = Ports.of(app)
    ports.replace(CollectorService, CollectorService(ports.get(JobTransport), OrphanNames(domains)))
    return dns


async def name(agent, environment_id: str, label: str) -> None:
    row = await PublishedHostnameModel.create(
        label=label,
        fqdn=f"{label}.dooservice.sh",
        target="203.0.113.10",
        owner_kind=str(HostnameOwner.ENVIRONMENT),
        owner_id=environment_id,
        agent_pk=agent.id,
    )
    await PublishedHostnameModel.filter(id=row.id).update(created_at=OLD)


async def test_cleaning_now_withdraws_only_the_names_of_environments_gone(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    with_a_zone(app)
    agent, owner = await server(factory)
    for environment_id, label in ((LIVE, "live"), (GONE, "gone"), (COPY, "copy")):
        await name(agent, environment_id, label)
    await TemporaryEnvironmentModel.create(
        environment_id=COPY, project_id=uuid.uuid4(), created_by=owner.id, expires_at=OLD, ended_at=OLD
    )
    fake_transport.replies["collector.run"] = {
        "ran": True,
        "removed": [{"kind": "container", "name": "odoo_x", "freed_bytes": 2048}],
        "environment_ids": [LIVE],
    }

    response = await client.post(f"/api/v2/agents/{agent.id}/collector/run")

    assert response.status_code == 200, response.text
    removed = [item["name"] for item in response.json()["run"]["removed"]]
    assert removed == ["odoo_x", "gone.dooservice.sh"]
    assert sorted(await PublishedHostnameModel.all().values_list("label", flat=True)) == ["copy", "live"]
    asked = next(args for _, kind, args in fake_transport.requests if kind == "collector.run")
    assert asked["now"] is True
    assert LIVE in asked["environment_ids"]
    history = (await client.get(f"/api/v2/agents/{agent.id}/collector/runs")).json()
    assert history["freed_bytes"] == 2048


async def test_a_server_that_says_it_has_nothing_loses_none_of_its_names(
    app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
) -> None:
    with_a_zone(app)
    agent, _ = await server(factory)
    for index in range(4):
        await name(agent, str(uuid.uuid4()), f"env{index}")
    fake_transport.replies["collector.run"] = {"ran": True, "removed": [], "environment_ids": []}

    response = await client.post(f"/api/v2/agents/{agent.id}/collector/run")

    assert response.json()["run"]["removed"] == []
    assert await PublishedHostnameModel.all().count() == 4


async def test_an_older_agent_is_told_to_update(client: AsyncClient, factory: Factory) -> None:
    agent, _ = await server(factory, "")

    response = await client.post(f"/api/v2/agents/{agent.id}/collector/run")

    assert response.status_code == 409
    assert response.json()["code"] == "collector_unavailable"
