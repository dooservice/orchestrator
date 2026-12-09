"""What the operator's cleanup of a deleted project's copies may take, and what it must not."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_orchestrator.modules.storage.backups.leftover_copies import LeftoverCopies
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory

NOW = datetime(2026, 11, 23, tzinfo=UTC)


async def a_copy(project_id: uuid.UUID, org_id: uuid.UUID, age_days: int, environment_id: str = "") -> BackupCopyModel:
    copy = await BackupCopyModel.create(
        backup_id=uuid.uuid4().hex,
        environment_id=environment_id or str(uuid.uuid4()),
        project_id=project_id,
        org_id=org_id,
        destination="primary",
        object_key=f"{org_id}/shop/shop/2026-10/a.tar",
        size_bytes=10,
        state=str(CopyState.STORED),
    )
    await BackupCopyModel.filter(id=copy.id).update(created_at=NOW - timedelta(days=age_days))
    return copy


async def found() -> set[str]:
    return {entry.environment_id for entry in await LeftoverCopies(None).found(NOW)}  # type: ignore[arg-type]


async def test_a_month_after_a_project_is_gone_its_copies_are_leftovers(client, factory: Factory) -> None:
    copy = await a_copy(uuid.uuid4(), uuid.uuid4(), 31)

    assert await found() == {copy.environment_id}


async def test_a_recent_copy_keeps_the_whole_environment(client, factory: Factory) -> None:
    project, org = uuid.uuid4(), uuid.uuid4()
    old = await a_copy(project, org, 60)
    await a_copy(project, org, 5, old.environment_id)

    assert await found() == set()


async def test_a_project_that_exists_is_never_a_leftover(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await a_copy(project.project_id, organization.id, 90)

    assert await found() == set()
