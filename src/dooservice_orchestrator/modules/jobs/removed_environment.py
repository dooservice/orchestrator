"""Fails what a deleted environment still had queued or running; a job only ends completed
or failed, and the error says why."""

from __future__ import annotations

from datetime import UTC, datetime

from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved
from dooservice_protocol import JobState

from .constants import REMOVED_ENVIRONMENT_ERROR
from .domain import JobFailureCode
from .models import JobModel


class RemovedEnvironment:
    @staticmethod
    async def clear(event: EnvironmentRemoved) -> int:
        return await JobModel.filter(
            environment_id=event.environment_id, status__in=[str(JobState.QUEUED), str(JobState.RUNNING)]
        ).update(
            status=str(JobState.FAILED),
            error=REMOVED_ENVIRONMENT_ERROR,
            error_code=JobFailureCode.ENVIRONMENT_DELETED,
            completed_at=datetime.now(UTC),
        )
