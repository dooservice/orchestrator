from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec

from dooservice_protocol import JobState

JobId = uuid.UUID


class JobFailureCode(StrEnum):
    """Why the orchestrator itself failed a job; each is a key of the panel's `errors` texts.

    A server names its own failures from `dooservice_protocol.FailureCode`, and those reach
    the job as it sent them.
    """

    SERVER_REMOVED = "server_removed"
    ENVIRONMENT_DELETED = "environment_deleted"


class Job(msgspec.Struct):
    """`error` is the English detail; `error_code` and `error_params` name it for the panel,
    and are empty when the agent that failed it is older than failure codes."""

    id: JobId
    agent_id: uuid.UUID
    user_id: uuid.UUID | None
    kind: str
    environment_id: str
    status: JobState
    error: str | None
    created_at: datetime
    completed_at: datetime | None
    stage: str = ""
    pct: int = 0
    error_code: str = ""
    error_params: dict[str, str | int] = msgspec.field(default_factory=dict)
