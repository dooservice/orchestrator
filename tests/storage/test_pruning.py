"""Running the retention policy across the fleet.

The sweep asks every agent, which is the side that holds the backups and their dates.
What is tested here is not the policy —that lives on the agent and is tested there,
without a database— but what this side does with the answers: adding them up, telling a
server that is off from one that refuses, and above all deleting nothing until asked.
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI
import nats.errors

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.storage.backups.pruning import FleetPruning
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def an_environment(factory: Factory, fake_transport: FakeTransport, reply: dict):
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="sales", org_id=org.id)
    await factory.usage(agent, project, org)
    fake_transport.replies["backup.retention"] = reply
    return org, agent


async def test_the_dry_run_is_the_default(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    """Pointing a first retention pass at a platform that has kept everything for months
    is not something to do blind."""
    await an_environment(factory, fake_transport, {"dry_run": True, "retired": 12, "bytes": 3 * 1024**3})

    outcome = await FleetPruning(fake_transport, AgentRepository()).run()

    _, _, args = fake_transport.requests[-1]
    assert args["dry_run"] is True
    assert outcome.dry_run is True
    assert "would retire" in outcome.summary()


async def test_applying_says_so_to_the_agent(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    await an_environment(factory, fake_transport, {"dry_run": False, "retired": 12, "bytes": 0})

    outcome = await FleetPruning(fake_transport, AgentRepository()).run(dry_run=False)

    _, _, args = fake_transport.requests[-1]
    assert args["dry_run"] is False
    assert "retired 12" in outcome.summary()


async def test_it_adds_up_what_would_be_freed(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    await an_environment(factory, fake_transport, {"dry_run": True, "retired": 79, "bytes": 5 * 1024**3})

    outcome = await FleetPruning(fake_transport, AgentRepository()).run()

    assert outcome.retired == 79
    assert round(outcome.freed_gb, 1) == 5.0


async def test_a_server_that_is_off_is_not_a_refusal(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """One comes back by itself and asking again is enough; the other needs somebody to look."""
    await an_environment(factory, fake_transport, {})
    fake_transport.errors["backup.retention"] = nats.errors.NoRespondersError()

    outcome = await FleetPruning(fake_transport, AgentRepository()).run()

    assert len(outcome.unreachable) == 1
    assert outcome.refused == {}
    assert outcome.retired == 0


async def test_an_agent_that_errors_is_reported_apart(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await an_environment(factory, fake_transport, {})
    fake_transport.errors["backup.retention"] = RuntimeError("environment not found")

    outcome = await FleetPruning(fake_transport, AgentRepository()).run()

    assert outcome.unreachable == []
    assert "environment not found" in next(iter(outcome.refused.values()))


async def test_forgetting_history_only_goes_to_agents_that_understand_it(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """An older agent would ignore `forget_history`, and the report would describe
    something it did not do. So it is not asked at all."""
    await an_environment(factory, fake_transport, {"dry_run": True, "retired": 9, "bytes": 50 * 1024**3})

    outcome = await FleetPruning(fake_transport, AgentRepository()).run(forget_history=True)

    assert [kind for _, kind, _ in fake_transport.requests].count("backup.retention") == 0
    assert len(outcome.too_old) == 1


async def test_an_agent_that_announces_it_is_asked_to_forget_history(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    _, agent = await an_environment(factory, fake_transport, {"dry_run": True, "retired": 9, "bytes": 50 * 1024**3})
    await AgentModel.filter(id=agent.id).update(announced_capabilities="console/1 retention/purge")

    outcome = await FleetPruning(fake_transport, AgentRepository()).run(forget_history=True)

    _, _, args = fake_transport.requests[-1]
    assert args["forget_history"] is True
    assert "latest_only" not in args
    assert outcome.retired == 9
    assert outcome.too_old == []


async def test_pruning_one_organization_leaves_the_others_alone(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await an_environment(factory, fake_transport, {"dry_run": True, "retired": 1, "bytes": 1})

    outcome = await FleetPruning(fake_transport, AgentRepository()).run(org_id=str(uuid.uuid4()))

    assert outcome.environments == 0
    assert fake_transport.requests == []
