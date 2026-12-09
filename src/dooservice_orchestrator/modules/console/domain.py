from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

import msgspec

from dooservice_models.constants import CONSOLE_MAX_SECONDS

SessionId = uuid.UUID


class ConsoleSession(msgspec.Struct):
    """The audit trail of a terminal. Written before the agent is asked, so a request that
    never reaches a server is still recorded."""

    id: SessionId
    org_id: uuid.UUID | None
    project_id: uuid.UUID
    environment_id: str
    agent_pk: uuid.UUID
    agent_id: str
    user_id: uuid.UUID
    tool: str
    production: bool
    started_at: datetime
    ended_at: datetime | None = None
    end_reason: str = ""
    exit_code: int | None = None
    error: str = ""

    @property
    def open(self) -> bool:
        """Derived rather than trusted: an agent that crashed never reports the end, so past
        the longest a session can last it is over."""
        if self.ended_at is not None:
            return False
        return datetime.now(UTC) - self.started_at < timedelta(seconds=CONSOLE_MAX_SECONDS)

    def held_by(self, user_id: uuid.UUID) -> bool:
        return self.user_id == user_id and self.open


class OpenedConsole(msgspec.Struct):
    session_id: SessionId
    agent_id: str
    nats_ws_url: str
    nats_creds: str
    expires_at: int


class ConsolePullRequest(msgspec.Struct):
    """One per pull request on an environment; publishing again updates it."""

    id: uuid.UUID
    org_id: uuid.UUID | None
    project_id: uuid.UUID
    environment_id: str
    session_id: SessionId
    user_id: uuid.UUID
    branch: str
    repository: str
    url: str
    number: int
    updated: bool
    published_at: datetime
