from __future__ import annotations

from datetime import datetime
import uuid

from dooservice_kernel.http import Response, Schema
from pydantic import Field

from dooservice_orchestrator.modules.identity.domain import User
from dooservice_protocol import JobState

from .domain import Job


class JobResponse(Schema):
    id: uuid.UUID
    kind: str
    status: JobState
    error: str | None
    created_at: datetime
    completed_at: datetime | None
    stage: str = ""
    pct: int = 0
    environment_id: str = ""
    agent_pk: uuid.UUID | None = None
    agent_name: str = ""
    error_code: str = ""
    error_params: dict[str, str | int] = Field(default_factory=dict)

    @classmethod
    def from_job(cls, job: Job, agent_name: str = "") -> JobResponse:
        return cls(
            id=job.id,
            kind=job.kind,
            status=job.status,
            error=job.error,
            created_at=job.created_at,
            completed_at=job.completed_at,
            stage=job.stage,
            pct=job.pct,
            environment_id=job.environment_id,
            agent_pk=job.agent_id,
            agent_name=agent_name,
            error_code=job.error_code,
            error_params=job.error_params,
        )


class JobHistoryResponse(JobResponse):
    requested_by: str = ""
    requested_by_email: str = ""

    @classmethod
    def of(cls, job: Job, agent_name: str, requester: User | None) -> JobHistoryResponse:
        return cls(
            **JobResponse.from_job(job, agent_name).model_dump(),
            requested_by=requester.display_name if requester else "",
            requested_by_email=requester.email if requester else "",
        )


class JobHistoryPage(Response):
    """`next_before` is the `before` of the next, older page; null on the last one."""

    items: list[JobHistoryResponse]
    next_before: str | None = None
