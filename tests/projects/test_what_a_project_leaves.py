"""A deleted project leaves nothing: each module takes its own rows away when told, and
once a day whatever any module still keeps of a project that is gone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.enrolment.enrollments import StaleEnrollmentSweeper
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.alerts.models import AlertModel
from dooservice_orchestrator.modules.console.models import ConsoleSessionModel
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.projects.reconciler import ProjectsReconciler
from dooservice_orchestrator.modules.resources.models import UsageDailyModel
from dooservice_orchestrator.testing.factories import Factory


async def an_alert(project_id: uuid.UUID, agent_id: uuid.UUID) -> None:
    await AlertModel.create(
        id=f"backup_failed:{project_id}",
        scope="environment",
        subject_id=project_id,
        agent_id=agent_id,
        project_id=project_id,
        kind="backup_failed",
        occurred_at=datetime.now(UTC),
    )


async def a_session(project_id: uuid.UUID, agent: AgentModel) -> None:
    await ConsoleSessionModel.create(
        project_id=project_id,
        environment_id="env-1",
        agent_pk=agent.id,
        agent_id=agent.agent_id,
        user_id=uuid.uuid4(),
        tool="shell",
    )


async def test_deleting_a_project_takes_its_alerts_and_console_sessions_too(
    client: AsyncClient, factory: Factory
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    await an_alert(project.project_id, agent.id)
    await a_session(project.project_id, agent)

    deleted = await client.delete(f"/api/v2/projects/{project.project_id}")

    assert deleted.status_code == 200, deleted.text
    assert await AlertModel.filter(project_id=project.project_id).count() == 0
    assert await ConsoleSessionModel.filter(project_id=project.project_id).count() == 0


async def test_the_daily_reconcile_clears_what_a_deletion_missed_and_keeps_the_usage_history(
    app: FastAPI, factory: Factory
) -> None:
    owner = await factory.user("owner@example.com")
    agent = await factory.agent()
    kept = await factory.project(owner, agent)
    gone = uuid.uuid4()
    for project_id in (kept.project_id, gone):
        await an_alert(project_id, agent.id)
        await a_session(project_id, agent)
    await UsageDailyModel.create(
        id=f"{gone}:today",
        day=datetime.now(UTC).date(),
        org_id=uuid.uuid4(),
        agent_id=agent.id,
        project_id=gone,
        environment_id=uuid.uuid4(),
        recorded_at=datetime.now(UTC),
    )

    await ProjectsReconciler(app.state.events).reconcile()

    assert await AlertModel.filter(project_id=gone).count() == 0
    assert await ConsoleSessionModel.filter(project_id=gone).count() == 0
    assert await AlertModel.filter(project_id=kept.project_id).count() == 1
    assert await ConsoleSessionModel.filter(project_id=kept.project_id).count() == 1
    assert await UsageDailyModel.filter(project_id=gone).count() == 1


async def test_with_no_project_at_all_the_reconcile_deletes_nothing(app: FastAPI, factory: Factory) -> None:
    agent = await factory.agent()
    await an_alert(uuid.uuid4(), agent.id)

    await ProjectsReconciler(app.state.events).reconcile()

    assert await AlertModel.all().count() == 1


async def test_a_machine_that_registered_and_never_reported_is_retired_after_a_day(
    app: FastAPI, factory: Factory
) -> None:
    quiet = await factory.agent(name="quiet", ownership=AgentOwnership.UNCLAIMED)
    fresh = await factory.agent(name="fresh", ownership=AgentOwnership.UNCLAIMED)
    owned = await factory.agent(name="owned")
    long_ago = datetime.now(UTC) - timedelta(days=2)
    await AgentModel.filter(id__in=[quiet.id, owned.id]).update(last_seen=long_ago, registered_at=long_ago)
    await AgentModel.filter(id=fresh.id).update(last_seen=datetime.now(UTC))

    retired = await StaleEnrollmentSweeper(Ports.of(app).get(PlatformDomainsPort)).sweep()

    assert retired == 1
    assert {agent.agent_id for agent in await AgentModel.all()} == {fresh.agent_id, owned.agent_id}
