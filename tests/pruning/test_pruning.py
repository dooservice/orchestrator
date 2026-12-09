"""Once a day each table loses the rows it no longer needs, and only those: what is still
running, still open or still recent stays."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_orchestrator.modules.alerts.models import AlertDeliveryModel, AlertModel
from dooservice_orchestrator.modules.alerts.repository import AlertRepository
from dooservice_orchestrator.modules.identity.models import SessionModel
from dooservice_orchestrator.modules.identity.repository import SessionRepository
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.testing.factories import Factory

LONG_AGO = datetime.now(UTC) - timedelta(days=400)


async def test_old_finished_jobs_go_and_running_ones_stay(client, factory: Factory) -> None:
    agent = await factory.agent()
    old = await JobModel.create(agent_id=agent.id, kind="env.start", status="completed")
    stuck = await JobModel.create(agent_id=agent.id, kind="env.start", status="running")
    recent = await JobModel.create(agent_id=agent.id, kind="env.start", status="failed")
    await JobModel.filter(id__in=[old.id, stuck.id]).update(created_at=LONG_AGO)

    assert await JobRepository().prune() == 1
    assert {job.id for job in await JobModel.all()} == {stuck.id, recent.id}


async def test_old_resolved_alerts_go_with_their_deliveries_and_open_ones_stay(client) -> None:
    def alert(alert_id: str, state: str) -> AlertModel:
        return AlertModel(
            id=alert_id,
            state=state,
            subject_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            kind="offline",
            occurred_at=LONG_AGO,
        )

    await alert("old", "resolved").save()
    await alert("open", "opened").save()
    await AlertDeliveryModel.create(alert_id="old", address="ana@example.com")

    assert await AlertRepository().prune() == 1
    assert [one.id for one in await AlertModel.all()] == ["open"]
    assert await AlertDeliveryModel.all().count() == 0


async def test_expired_sessions_go(client, factory: Factory) -> None:
    user = await factory.user("ana@example.com")
    await SessionRepository().create(user.id, ttl_seconds=3600)
    await SessionRepository().create(user.id, ttl_seconds=-1)

    assert await SessionRepository().prune() == 1
    assert await SessionModel.all().count() == 1
