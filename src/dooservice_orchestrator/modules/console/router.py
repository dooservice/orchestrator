from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, Response

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.audit.api import ProjectActionsDep
from dooservice_orchestrator.modules.audit.domain import AuditAction
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .dependencies import ConsoleBackupDep, ConsoleServiceDep
from .repository import ConsoleSessionRepository
from .schemas import ConsoleOpenedResponse, ConsolePullRequestResponse, ConsoleSessionResponse, OpenConsoleRequest

ConsoleAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.ENVIRONMENT_CONSOLE))]
ConsoleHistoryAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_CONSOLE))]


class ConsoleController:
    def __init__(self) -> None:
        self.router = APIRouter(
            prefix="/projects/{project_id}/environments/{environment_id}/console",
            tags=["console"],
        )
        self.router.add_api_route(
            "",
            self.open,
            methods=["POST"],
            status_code=201,
            response_model=ConsoleOpenedResponse,
        )
        self.router.add_api_route(
            "",
            self.recent,
            methods=["GET"],
            response_model=list[ConsoleSessionResponse],
        )
        self.router.add_api_route(
            "/pull-requests",
            self.pull_requests,
            methods=["GET"],
            response_model=list[ConsolePullRequestResponse],
        )
        self.router.add_api_route(
            "/{session_id}/credentials",
            self.renew,
            methods=["POST"],
            response_model=ConsoleOpenedResponse,
        )
        self.router.add_api_route("/{session_id}", self.close, methods=["DELETE"], status_code=204)

    async def open(
        self,
        environment_id: str,
        data: OpenConsoleRequest,
        access: ConsoleAccess,
        consoles: ConsoleServiceDep,
        backups: ConsoleBackupDep,
        audit: ProjectActionsDep,
    ) -> ConsoleOpenedResponse:
        """A production session is written in the trail too, by the id `console_sessions` keeps it under."""
        opened = await consoles.open(
            access,
            environment_id,
            data.tool,
            data.cols,
            data.rows,
            data.language,
        )
        session = await ConsoleSessionRepository().get(opened.session_id)
        if session.production:
            await backups.begin(access, session)
            await audit.on_environment(
                access,
                AuditAction.CONSOLE_PRODUCTION_OPENED,
                environment_id,
                {"session_id": str(session.id), "tool": session.tool},
            )
        return ConsoleOpenedResponse.of(opened)

    async def recent(
        self,
        environment_id: str,
        access: ConsoleHistoryAccess,
        consoles: ConsoleServiceDep,
    ) -> list[ConsoleSessionResponse]:
        sessions = await consoles.recent(access, environment_id)
        users = {user_id: await UserRepository().get(user_id) for user_id in {session.user_id for session in sessions}}
        return [
            ConsoleSessionResponse.of(session, users[session.user_id].display_name or users[session.user_id].email)
            for session in sessions
        ]

    async def pull_requests(
        self,
        environment_id: str,
        access: ConsoleHistoryAccess,
        consoles: ConsoleServiceDep,
    ) -> list[ConsolePullRequestResponse]:
        pull_requests = await consoles.published(access, environment_id)
        users = {user_id: await UserRepository().get(user_id) for user_id in {pull.user_id for pull in pull_requests}}
        return [
            ConsolePullRequestResponse.of(pull, users[pull.user_id].display_name or users[pull.user_id].email)
            for pull in pull_requests
        ]

    async def renew(
        self,
        session_id: uuid.UUID,
        access: ConsoleAccess,
        consoles: ConsoleServiceDep,
    ) -> ConsoleOpenedResponse:
        return ConsoleOpenedResponse.of(await consoles.renew(access, session_id))

    async def close(self, session_id: uuid.UUID, access: ConsoleAccess, consoles: ConsoleServiceDep) -> Response:
        await consoles.close(access, session_id)
        return Response(status_code=204)
