from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_protocol import PublishedPullRequest

from .constants import CONSOLE_ERROR_CHARACTERS
from .domain import ConsolePullRequest, ConsoleSession, SessionId
from .errors import ConsoleSessionNotFoundError
from .models import ConsolePullRequestModel, ConsoleSessionModel


class ConsoleSessionRepository:
    async def forget_project(self, project_id: uuid.UUID) -> None:
        await ConsoleSessionModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await ConsoleSessionModel.exclude(project_id__in=list(existing)).delete()

    async def forget_environments(self, environment_ids: frozenset[str]) -> None:
        await ConsoleSessionModel.filter(environment_id__in=list(environment_ids)).delete()

    async def create(
        self,
        org_id: uuid.UUID | None,
        project_id: uuid.UUID,
        environment_id: str,
        agent_pk: uuid.UUID,
        agent_id: str,
        user_id: uuid.UUID,
        tool: str,
        production: bool,
    ) -> ConsoleSession:
        model = await ConsoleSessionModel.create(
            org_id=org_id,
            project_id=project_id,
            environment_id=environment_id,
            agent_pk=agent_pk,
            agent_id=agent_id,
            user_id=user_id,
            tool=tool,
            production=production,
        )
        return model.to_struct()

    async def get(self, session_id: SessionId) -> ConsoleSession:
        model = await ConsoleSessionModel.get_or_none(id=session_id)
        if model is None:
            raise ConsoleSessionNotFoundError(str(session_id))
        return model.to_struct()

    async def end(
        self,
        session_id: SessionId,
        reason: str,
        exit_code: int | None = None,
        agent_id: str | None = None,
    ) -> bool:
        """The first account of an ending is kept. `agent_id` restricts it to sessions that
        agent carries."""
        rows = ConsoleSessionModel.filter(id=session_id, ended_at=None)
        if agent_id is not None:
            rows = rows.filter(agent_id=agent_id)
        updated = await rows.update(ended_at=datetime.now(UTC), end_reason=reason, exit_code=exit_code)
        return updated > 0

    async def note_error(self, session_id: SessionId, message: str, agent_id: str | None = None) -> None:
        rows = ConsoleSessionModel.filter(id=session_id)
        if agent_id is not None:
            rows = rows.filter(agent_id=agent_id)
        await rows.update(error=message[:CONSOLE_ERROR_CHARACTERS])

    async def list_for_environment(
        self,
        project_id: uuid.UUID,
        environment_id: str,
        limit: int,
    ) -> list[ConsoleSession]:
        models = (
            await ConsoleSessionModel.filter(project_id=project_id, environment_id=environment_id)
            .order_by("-started_at")
            .limit(limit)
        )
        return [model.to_struct() for model in models]


class ConsolePullRequestRepository:
    async def forget_project(self, project_id: uuid.UUID) -> None:
        await ConsolePullRequestModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await ConsolePullRequestModel.exclude(project_id__in=list(existing)).delete()

    async def forget_environments(self, environment_ids: frozenset[str]) -> None:
        await ConsolePullRequestModel.filter(environment_id__in=list(environment_ids)).delete()

    async def record(self, session: ConsoleSession, branch: str, pull_request: PublishedPullRequest) -> None:
        await ConsolePullRequestModel.update_or_create(
            defaults={
                "org_id": session.org_id,
                "session_id": session.id,
                "user_id": session.user_id,
                "branch": branch,
                "repository": pull_request.repository,
                "number": pull_request.number,
                "updated": pull_request.updated,
                "published_at": datetime.now(UTC),
            },
            project_id=session.project_id,
            environment_id=session.environment_id,
            url=pull_request.url,
        )

    async def list_for_environment(
        self,
        project_id: uuid.UUID,
        environment_id: str,
        limit: int,
    ) -> list[ConsolePullRequest]:
        models = (
            await ConsolePullRequestModel.filter(project_id=project_id, environment_id=environment_id)
            .order_by("-published_at")
            .limit(limit)
        )
        return [model.to_struct() for model in models]
