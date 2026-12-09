"""Adopting the backups that already existed.

Written after the first run against production adopted nothing: it asked for backups
by project name, and the job takes an environment id. Every agent answered with a
decoding error, and the summary called them offline — so the report sent somebody to
look at servers that were up and answering.
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI
import nats.errors

from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.storage.backups.adoption import BackupAdoption
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

from .conftest import build_storage

DESTINO = "location-1"


def named(name: str) -> str:
    """The id a server gives a backup is a UUID; the tests call each by a name."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


def a_backup(backup_id: str, storage_type: str = "s3", size: int = 4096, status: str = "completed") -> dict:
    return {
        "id": named(backup_id),
        "environment_id": str(uuid.uuid4()),
        "filename": f"sales/{backup_id}.zip",
        "size_bytes": size,
        "storage_type": storage_type,
        "status": status,
    }


async def seed(factory: Factory, fake_transport: FakeTransport, backups: list[dict]):
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="sales", org_id=org.id)
    await factory.usage(agent, project, org)
    fake_transport.replies["query.backups"] = {"backups": backups}
    return org, agent


async def test_the_agent_is_asked_by_environment_not_by_project(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The exact failure: a project name where the job wanted an environment id, so
    every agent refused and nothing was adopted."""
    await seed(factory, fake_transport, [a_backup("b1")])
    storage, _ = build_storage()

    await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    _, kind, args = fake_transport.requests[-1]
    assert kind == "query.backups"
    assert set(args) == {"environment_id"}


async def test_stored_backups_are_recorded_against_the_destination(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await seed(factory, fake_transport, [a_backup("b1"), a_backup("b2")])
    storage, _ = build_storage()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert outcome.adopted == 2
    rows = await BackupCopyModel.all()
    assert {row.backup_id for row in rows} == {named("b1"), named("b2")}
    assert {row.state for row in rows} == {str(CopyState.STORED)}
    assert {row.destination for row in rows} == {DESTINO}


async def test_backups_already_on_the_server_are_left_alone(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """A local backup has no object anywhere to point a row at."""
    await seed(factory, fake_transport, [a_backup("b1", storage_type="local")])
    storage, _ = build_storage()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert (outcome.adopted, outcome.skipped_local) == (0, 1)
    assert await BackupCopyModel.all().count() == 0


async def test_running_it_twice_adopts_each_backup_once(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Servers that were off get picked up on the next run, so it has to be safe to
    repeat."""
    await seed(factory, fake_transport, [a_backup("b1")])
    storage, _ = build_storage()

    await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()
    await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert await BackupCopyModel.filter(backup_id=named("b1")).count() == 1


async def test_a_server_that_is_off_is_not_reported_as_a_refusal(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """The two are different problems: one comes back on its own, the other needs
    somebody. Reporting a refusal as an outage is what sent the first run looking at
    healthy servers."""
    await seed(factory, fake_transport, [a_backup("b1")])
    fake_transport.errors["query.backups"] = nats.errors.NoRespondersError()
    storage, _ = build_storage()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert len(outcome.unreachable) == 1
    assert outcome.refused == {}


async def test_a_server_that_answers_with_an_error_is_a_refusal(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await seed(factory, fake_transport, [a_backup("b1")])
    fake_transport.errors["query.backups"] = RuntimeError("Object missing required field `environment_id`")
    storage, _ = build_storage()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert outcome.unreachable == []
    assert "environment_id" in next(iter(outcome.refused.values()))


async def test_backups_the_agent_already_retired_are_not_adopted(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """An agent lists every backup it ever took, including the ones it dropped months
    ago. Their objects are gone, so a row for them points at nothing — and the first
    real run of this command filed hundreds of exactly those."""
    await seed(
        factory,
        fake_transport,
        [a_backup("alive"), a_backup("retired", status="dropped"), a_backup("failed", status="failed")],
    )
    storage, _ = build_storage()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    assert outcome.adopted == 1
    assert outcome.skipped_gone == 2
    assert {row.backup_id for row in await BackupCopyModel.all()} == {named("alive")}


async def test_rebuilding_clears_the_old_rows_without_touching_objects(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """How a register written wrong gets fixed: the rows go, the backups do not."""
    await seed(factory, fake_transport, [a_backup("b1")])
    storage, presign = build_storage()
    await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run()

    outcome = await BackupAdoption(storage, fake_transport, AgentRepository(), DESTINO).run(rebuild=True)

    assert outcome.forgotten == 1
    assert outcome.adopted == 1
    assert presign.removed == []
    assert await BackupCopyModel.filter(backup_id=named("b1")).count() == 1
