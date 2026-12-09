"""A backup of every production environment, asked by the operator, one at a time."""

from __future__ import annotations

from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.service import JobDispatcher
from dooservice_orchestrator.modules.storage.backups.fleet_backups import FleetBackups
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


def fleet(transport: FakeTransport) -> FleetBackups:
    dispatcher = JobDispatcher(transport, JobRepository(), AgentReleases(AgentsConfig()))
    return FleetBackups(dispatcher, AgentRepository(), poll_seconds=0)


async def two_environments(factory: Factory):
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="sales", org_id=org.id)
    production = await factory.usage(agent, project, org, mode="production")
    await factory.usage(agent, project, org, mode="development")
    return production


async def test_the_dry_run_asks_for_nothing(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    await two_environments(factory)

    outcome = await fleet(fake_transport).run()

    assert len(outcome.done) == 1
    assert fake_transport.dispatches == []


async def test_only_production_is_backed_up_and_each_is_awaited(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    production = await two_environments(factory)
    fleet_backups = fleet(fake_transport)

    async def finished(job_id) -> str:
        await JobModel.filter(id=job_id).update(status="completed")
        return await FleetBackups.outcome_of(fleet_backups, job_id)

    fleet_backups.outcome_of = finished
    outcome = await fleet_backups.run(dry_run=False, report=lambda line: None)

    [(_, kind, args)] = fake_transport.dispatches
    assert kind == "backup.create"
    assert args["environment_id"] == str(production.environment_id)
    assert outcome.failed == {}
    assert len(outcome.done) == 1


async def test_a_backup_that_fails_says_why(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    await two_environments(factory)
    fleet_backups = fleet(fake_transport)

    async def failed(job_id) -> str:
        await JobModel.filter(id=job_id).update(status="failed", error="Backup failed: disk full")
        return await FleetBackups.outcome_of(fleet_backups, job_id)

    fleet_backups.outcome_of = failed
    outcome = await fleet_backups.run(dry_run=False, report=lambda line: None)

    assert list(outcome.failed.values()) == ["Backup failed: disk full"]
    assert "1 failed" in outcome.summary()


async def test_an_offline_server_is_skipped_rather_than_waited_for(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Its job would sit queued until it came back, and every environment after it with it."""
    production = await two_environments(factory)
    await AgentModel.filter(id=production.agent_id).update(last_seen=None)

    outcome = await fleet(fake_transport).run(dry_run=False, report=lambda line: None)

    assert fake_transport.dispatches == []
    assert list(outcome.failed.values()) == ["its server is offline"]
