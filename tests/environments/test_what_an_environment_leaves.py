"""A deleted environment leaves no usage history or console session, nor did one deleted before."""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.console.models import ConsoleSessionModel
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.environments.removal import EnvironmentRemoval
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort
from dooservice_orchestrator.modules.projects.reconciler import ProjectsReconciler
from dooservice_orchestrator.modules.resources.models import UsageDailyModel
from dooservice_orchestrator.testing.factories import Factory
from dooservice_protocol import JobState
from dooservice_protocol.jobs import JobKind


async def kept_of(project_id: uuid.UUID, environment_id: uuid.UUID, agent: AgentModel) -> None:
    await UsageDailyModel.create(
        id=f"{environment_id}:today",
        day=datetime.now(UTC).date(),
        org_id=uuid.uuid4(),
        agent_id=agent.id,
        project_id=project_id,
        environment_id=environment_id,
        recorded_at=datetime.now(UTC),
    )
    await ConsoleSessionModel.create(
        project_id=project_id,
        environment_id=str(environment_id),
        agent_pk=agent.id,
        agent_id=agent.agent_id,
        user_id=uuid.uuid4(),
        tool="shell",
    )


async def test_a_removed_environment_takes_its_usage_history_and_console_sessions(
    app: FastAPI, factory: Factory
) -> None:
    owner = await factory.user("owner@example.com")
    agent = await factory.agent()
    project = await factory.project(owner, agent)
    removed, removed_before, living = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for environment_id in (removed, removed_before, living):
        await kept_of(project.project_id, environment_id, agent)
    await JobModel.create(
        agent_id=agent.id,
        kind=str(JobKind.ENV_DELETE),
        environment_id=str(removed_before),
        status=str(JobState.COMPLETED),
    )
    ports = Ports.of(app)

    await EnvironmentRemoval(
        ports.get(JobTransport), ports.get(PlatformDomainsPort), ports.get(CodeReadingPort), ports.get(Events)
    ).conclude(project.project_id, str(removed))
    await ProjectsReconciler(ports.get(Events)).reconcile()

    assert {row.environment_id for row in await UsageDailyModel.all()} == {living}
    assert {row.environment_id for row in await ConsoleSessionModel.all()} == {str(living)}
