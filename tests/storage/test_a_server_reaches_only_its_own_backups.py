"""A server of an organization reaches the backups of its own environments, not another
server's: an agent that names another server's backup is refused, key and all."""

from __future__ import annotations

from fastapi import FastAPI
import pytest

from dooservice_orchestrator.modules.storage.agent_scope import AgentScope
from dooservice_orchestrator.modules.storage.errors import BackupNotYoursError, EnvironmentNotOnThisServerError
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.testing.factories import Factory


async def test_only_the_server_its_project_is_on_reaches_a_backup(app: FastAPI, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    holder = await factory.agent(owner_org_id=organization.id)
    other = await factory.agent(owner_org_id=organization.id)
    project = await factory.project(owner, holder, org_id=organization.id)
    environment = await factory.usage(holder, project, organization)
    await BackupCopyModel.create(
        backup_id="bkp-1",
        environment_id=str(environment.environment_id),
        org_id=organization.id,
        destination="location-1",
        object_key="key",
        state=str(CopyState.STORED),
    )

    assert await AgentScope(holder.to_struct()).holds_backup("bkp-1")
    with pytest.raises(BackupNotYoursError):
        await AgentScope(other.to_struct()).ensure(backup_id="bkp-1")
    with pytest.raises(EnvironmentNotOnThisServerError):
        await AgentScope(other.to_struct()).ensure(environment_id=str(environment.environment_id))


async def test_an_environment_nobody_reported_yet_is_let_through(app: FastAPI, factory: Factory) -> None:
    """A server backs up an environment it just made before any reading of it arrives."""
    agent = await factory.agent()

    assert await AgentScope(agent.to_struct()).holds_environment("2f6d2f1e-0d4b-4b8a-9d55-5c1f0a9e7c11")
