"""What is wrong with an environment's backups, read from facts and nothing else."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import uuid

from dooservice_orchestrator.modules.alerts.backup_detector import BackupDetector
from dooservice_orchestrator.modules.alerts.domain import AlertKind
from dooservice_orchestrator.modules.storage.backups.health import EnvironmentBackups

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
MB = 1024**2


@dataclass
class Row:
    environment_id: uuid.UUID = field(default_factory=uuid.uuid4)
    environment_name: str = "shop"
    project_id: uuid.UUID = field(default_factory=uuid.uuid4)
    mode: str = "production"
    backup_local_bytes: int = 200 * MB
    backup_remote_bytes: int = 0


def kinds(row: Row, facts: EnvironmentBackups) -> list[AlertKind]:
    return [alert.kind for alert in BackupDetector().problems("agent", [row], {str(row.environment_id): facts}, NOW)]


def facts_of(row: Row, **values) -> EnvironmentBackups:
    return EnvironmentBackups(str(row.environment_id), **values)


def test_a_nightly_copy_from_last_night_is_fine() -> None:
    row = Row()

    assert kinds(row, facts_of(row, offsite_expected=True, newest_stored_at=NOW - timedelta(hours=9))) == []


def test_production_without_a_copy_off_its_server_for_a_day_is_told() -> None:
    row = Row()
    facts = facts_of(row, offsite_expected=True, newest_stored_at=NOW - timedelta(hours=30))

    assert kinds(row, facts) == [AlertKind.BACKUP_NOT_OFFSITE]


def test_backups_that_never_left_the_server_are_told_too() -> None:
    row = Row()

    assert kinds(row, facts_of(row, offsite_expected=True)) == [AlertKind.BACKUP_NOT_OFFSITE]


def test_a_brand_new_environment_is_not_told_before_its_first_backup() -> None:
    row = Row(backup_local_bytes=0)

    assert kinds(row, facts_of(row, offsite_expected=True)) == []


def test_a_plan_that_keeps_backups_on_the_server_is_not_told() -> None:
    row = Row()

    assert kinds(row, facts_of(row, offsite_expected=False)) == []


def test_development_is_never_judged() -> None:
    row = Row(mode="development")

    assert kinds(row, facts_of(row, offsite_expected=True)) == []


def test_an_emptied_database_is_told() -> None:
    row = Row()
    facts = facts_of(row, newest_stored_at=NOW, newest_bytes=3 * MB, previous_bytes=200 * MB)

    assert kinds(row, facts) == [AlertKind.BACKUP_SUSPICIOUS]


def test_copies_growing_a_fifth_in_a_week_are_told() -> None:
    row = Row()
    growing = facts_of(row, week_ago_bytes=10 * 1024**3, stored_bytes=13 * 1024**3)
    noise = facts_of(row, week_ago_bytes=100 * MB, stored_bytes=300 * MB)

    assert kinds(row, growing) == [AlertKind.BACKUP_GROWING]
    assert kinds(row, noise) == [], "a few hundred megabytes is not worth a mail"


def test_a_failed_restore_test_is_told() -> None:
    row = Row()

    assert kinds(row, facts_of(row, check_failed=True)) == [AlertKind.RESTORE_TEST_FAILED]
