"""Once a week each server restores one production environment, in its own quiet hours."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_transport.protocol.update_schedule import UpdateSchedule, UpdateWindow
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.storage.backups.check_reason import CheckReason
from dooservice_orchestrator.modules.storage.backups.keeper import StorageKeeper
from dooservice_orchestrator.modules.storage.backups.quiet_hours import QuietHours
from dooservice_orchestrator.modules.storage.backups.restore_tests import RestoreTests
from dooservice_orchestrator.modules.storage.models import BackupCheckModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport

VERDICT = {"backup_id": "b1", "ok": True, "tables": 812, "users": 14, "errors": 0}
SUNDAY_03_LIMA = datetime(2026, 10, 11, 8, 0, tzinfo=UTC)


async def production_on_a_server(factory: Factory, capable: bool = True, timezone: str = "America/Lima"):
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    await AgentModel.filter(id=agent.id).update(
        announced_capabilities="backup/verify" if capable else "", last_seen=datetime.now(UTC), update_timezone=timezone
    )
    project = await factory.project(owner, agent, name="shop", org_id=org.id)
    return await factory.usage(agent, project, org, mode="production")


def test_each_server_is_due_in_its_own_window() -> None:
    """03:00 in Lima is 05:00 in Buenos Aires and 10:00 in Madrid: due in the first two."""
    window = UpdateWindow(2, 6)

    assert QuietHours.sunday(UpdateSchedule(timezone="America/Lima", maintenance_window=window), SUNDAY_03_LIMA)
    buenos_aires = UpdateSchedule(timezone="America/Argentina/Buenos_Aires", maintenance_window=window)
    assert QuietHours.sunday(buenos_aires, SUNDAY_03_LIMA)
    madrid = UpdateSchedule(timezone="Europe/Madrid", maintenance_window=window)
    assert not QuietHours.sunday(madrid, SUNDAY_03_LIMA)
    assert QuietHours.sunday(madrid, SUNDAY_03_LIMA - timedelta(hours=6))


def test_a_saturday_night_is_not_sunday_where_the_server_is() -> None:
    """Sunday 03:00 UTC is still Saturday in Lima."""
    lima = UpdateSchedule(timezone="America/Lima", maintenance_window=UpdateWindow(2, 5))

    assert not QuietHours.sunday(lima, datetime(2026, 10, 11, 3, 0, tzinfo=UTC))


async def test_a_server_in_its_window_is_asked_and_the_verdict_is_kept(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    production = await production_on_a_server(factory)
    fake_transport.replies["backup.verify"] = VERDICT
    tests = RestoreTests(fake_transport, AgentRepository())

    started = await tests.run(SUNDAY_03_LIMA)
    await tests.settle()

    check = await BackupCheckModel.get(environment_id=str(production.environment_id))
    assert started == 1
    assert (check.ok, check.tables, check.users) == (True, 812, 14)


async def test_a_server_outside_its_window_is_left_for_later(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await production_on_a_server(factory, timezone="Europe/Madrid")

    assert await RestoreTests(fake_transport, AgentRepository()).run(SUNDAY_03_LIMA) == 0


async def test_an_environment_tested_this_week_is_not_tested_again(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    production = await production_on_a_server(factory)
    await BackupCheckModel.create(environment_id=str(production.environment_id), agent_id=production.agent_id, ok=True)

    assert await RestoreTests(fake_transport, AgentRepository()).run(SUNDAY_03_LIMA) == 0


async def test_an_agent_that_cannot_test_yet_is_left_alone(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    await production_on_a_server(factory, capable=False)

    assert await RestoreTests(fake_transport, AgentRepository()).run(SUNDAY_03_LIMA) == 0


class Counting:
    def __init__(self) -> None:
        self.runs = 0

    async def run(self, *_, **__) -> int:
        self.runs += 1
        return 0

    async def record(self, today) -> int:
        self.runs += 1
        return 0


async def test_the_keeper_sweeps_once_a_day_and_offers_tests_every_hour() -> None:
    sweep, figures, tests = Counting(), Counting(), Counting()
    keeper = StorageKeeper(sweep, figures, tests, Counting(), Counting())
    saturday = datetime(2026, 10, 10, 10, 0, tzinfo=UTC)

    for hour in range(26):
        await keeper.due(saturday + timedelta(hours=hour))

    assert (sweep.runs, figures.runs, tests.runs) == (2, 2, 26)


def check(**fields) -> BackupCheckModel:
    return BackupCheckModel(environment_id="e1", agent_id="00000000-0000-0000-0000-000000000001", **fields)


def test_a_failed_test_is_told_by_its_reason_not_by_psql() -> None:
    """The first Sunday every server failed on a role it did not have; psql's words stay here."""
    refused = 'psql: error: connection to server at "dooservice-postgres-backend" failed: FATAL: password'

    assert CheckReason.of(check(ok=True, tables=812, users=14)) == CheckReason.NONE
    assert CheckReason.of(check(detail=f"errors=\n{refused}")) == CheckReason.CONNECTION
    assert CheckReason.of(check(detail="errors=3\ntables=812\nusers=14")) == CheckReason.RESTORE_ERRORS
    assert CheckReason.of(check(detail="errors=0\ntables=0\nusers=0")) == CheckReason.INCOMPLETE
    assert CheckReason.of(check(skipped="needs 21 GB free")) == CheckReason.NO_ROOM
    assert CheckReason.of(check(skipped="no completed backup to test")) == CheckReason.NOTHING
