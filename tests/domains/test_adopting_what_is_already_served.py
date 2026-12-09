"""Names published before the orchestrator kept a record of them.

Every environment made before 15.10.0 was named by its own agent, so production has
projects whose names resolve perfectly and that this side has never heard of. They are
the ones that would stay behind when a server changes address.
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.domains.adoption import HostnameAdoption
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.repository import PublishedHostnameRepository
from dooservice_orchestrator.modules.projects.repository import ProjectRepository
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import JobKind

from .test_published_hostnames import BASE, domains_for


class TestAdoptingWhatIsAlreadyServed:
    async def seed_project(self, factory: Factory, agent: AgentModel, project_name: str) -> uuid.UUID:
        owner = await factory.user(f"{project_name}@example.com")
        organization = await factory.org(owner)
        project_id = uuid.uuid4()
        await ProjectRepository().register(
            project_id,
            agent.id,
            owner.id,
            organization.id,
            project_name,
            "19.0",
            "eu",
            has_repository=False,
            repo_full_name=None,
        )
        return project_id

    def environment(self, primary_domain: str, environment_id: uuid.UUID | None = None) -> dict:
        return {
            "id": str(environment_id or uuid.uuid4()),
            "mode": "production",
            "config": {"primary_domain": primary_domain},
        }

    async def test_a_name_the_agent_published_becomes_a_row(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        agent = await factory.agent(name="vps-1", server_ip="203.0.113.10")
        await self.seed_project(factory, agent, "proyelectric")
        environment_id = uuid.uuid4()
        fake_transport.replies[str(JobKind.QUERY_ENVIRONMENTS)] = {
            "environments": [self.environment(f"proyelectric.{BASE}", environment_id)]
        }
        domains, dns = domains_for()

        outcome = await HostnameAdoption(domains, fake_transport, AgentRepository(), ProjectRepository()).run(
            apply=True
        )

        assert outcome.adopted == [f"proyelectric.{BASE}"]
        row = await PublishedHostnameRepository.find(HostnameOwner.ENVIRONMENT, str(environment_id))
        assert row is not None
        assert row.fqdn == f"proyelectric.{BASE}"
        assert row.target == "203.0.113.10"
        assert row.agent_pk == agent.id
        assert dns.written == [(f"proyelectric.{BASE}", "203.0.113.10")]

    async def test_without_apply_it_only_says_what_it_would_do(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        agent = await factory.agent(name="vps-1", server_ip="203.0.113.10")
        await self.seed_project(factory, agent, "proyelectric")
        fake_transport.replies[str(JobKind.QUERY_ENVIRONMENTS)] = {
            "environments": [self.environment(f"proyelectric.{BASE}")]
        }
        domains, dns = domains_for()

        outcome = await HostnameAdoption(domains, fake_transport, AgentRepository(), ProjectRepository()).run()

        assert outcome.adopted == [f"proyelectric.{BASE}"]
        assert await PublishedHostnameRepository.list_all() == []
        assert dns.written == []

    async def test_a_name_already_on_file_is_left_alone(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        """Running it twice must not write a second row nor call the provider again."""
        agent = await factory.agent(name="vps-1", server_ip="203.0.113.10")
        await self.seed_project(factory, agent, "proyelectric")
        fake_transport.replies[str(JobKind.QUERY_ENVIRONMENTS)] = {
            "environments": [self.environment(f"proyelectric.{BASE}", uuid.uuid4())]
        }
        domains, dns = domains_for()
        adoption = HostnameAdoption(domains, fake_transport, AgentRepository(), ProjectRepository())
        await adoption.run(apply=True)

        outcome = await adoption.run(apply=True)

        assert outcome.adopted == []
        assert outcome.known == 1
        assert len(dns.written) == 1

    async def test_a_customers_own_domain_is_not_ours_to_record(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        """It resolves in somebody else's zone and the instance is answering on it."""
        agent = await factory.agent(name="vps-1", server_ip="203.0.113.10")
        await self.seed_project(factory, agent, "proyelectric")
        fake_transport.replies[str(JobKind.QUERY_ENVIRONMENTS)] = {
            "environments": [self.environment("odoo.proyelectric.com")]
        }
        domains, dns = domains_for()

        outcome = await HostnameAdoption(domains, fake_transport, AgentRepository(), ProjectRepository()).run(
            apply=True
        )

        assert outcome.adopted == []
        assert outcome.foreign == ["odoo.proyelectric.com"]
        assert dns.written == []

    async def test_a_server_that_is_off_is_reported_and_not_counted_as_done(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        agent = await factory.agent(name="vps-1", server_ip="203.0.113.10")
        await self.seed_project(factory, agent, "proyelectric")
        fake_transport.offline = True
        domains, dns = domains_for()

        outcome = await HostnameAdoption(domains, fake_transport, AgentRepository(), ProjectRepository()).run(
            apply=True
        )

        assert outcome.unreachable == ["proyelectric"]
        assert outcome.adopted == []
        assert dns.written == []
