from __future__ import annotations

from datetime import datetime
import uuid

from pydantic import Field
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import LanguageTag
from dooservice_protocol import ConsoleTool

from .domain import ConsolePullRequest, ConsoleSession, OpenedConsole


class OpenConsoleRequest(Schema):
    """`language` is the dashboard's, which the AI tools answer in."""

    tool: ConsoleTool = ConsoleTool.SHELL
    cols: int = Field(default=80, ge=10, le=500)
    rows: int = Field(default=24, ge=5, le=200)
    language: LanguageTag = ""


class ConsoleOpenedResponse(Schema):
    session_id: uuid.UUID
    agent_id: str
    nats_ws_url: str
    nats_creds: str
    expires_at: int

    @classmethod
    def of(cls, opened: OpenedConsole) -> ConsoleOpenedResponse:
        return cls(
            session_id=opened.session_id,
            agent_id=opened.agent_id,
            nats_ws_url=opened.nats_ws_url,
            nats_creds=opened.nats_creds,
            expires_at=opened.expires_at,
        )


class ConsoleSessionResponse(Schema):
    id: uuid.UUID
    environment_id: str
    user_id: uuid.UUID
    tool: str
    started_at: datetime
    ended_at: datetime | None
    end_reason: str
    exit_code: int | None
    open: bool
    production: bool = False
    opened_by: str = ""

    @classmethod
    def of(cls, session: ConsoleSession, opened_by: str = "") -> ConsoleSessionResponse:
        return cls(
            id=session.id,
            environment_id=session.environment_id,
            user_id=session.user_id,
            tool=session.tool,
            started_at=session.started_at,
            ended_at=session.ended_at,
            end_reason=session.end_reason,
            exit_code=session.exit_code,
            open=session.open,
            production=session.production,
            opened_by=opened_by,
        )


class ConsolePullRequestResponse(Schema):
    repository: str
    number: int
    url: str
    updated: bool
    branch: str
    published_at: datetime
    published_by: str = ""

    @classmethod
    def of(cls, pull_request: ConsolePullRequest, published_by: str = "") -> ConsolePullRequestResponse:
        return cls(
            repository=pull_request.repository,
            number=pull_request.number,
            url=pull_request.url,
            updated=pull_request.updated,
            branch=pull_request.branch,
            published_at=pull_request.published_at,
            published_by=published_by,
        )
