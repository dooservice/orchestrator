"""Every job an organization's servers ran, from every member, readable by any member."""

from __future__ import annotations

from typing import Annotated
import uuid

from dooservice_kernel.paging import PageCursor, UnreadableCursorError
from fastapi import APIRouter, Query

from dooservice_orchestrator.modules.identity.api import CurrentUserId, UserRepository, UserRepositoryDep
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_protocol import JobState

from .constants import HISTORY_MAX_PAGE, HISTORY_PAGE
from .dependencies import JobRepositoryDep
from .ports import JobAgents, JobAgentsDep
from .repository import JobRepository
from .schemas import JobHistoryPage, JobHistoryResponse


class JobHistory:
    """The organization's servers bound the answer whatever the filters say."""

    def __init__(self, jobs: JobRepository, users: UserRepository, agents: JobAgents) -> None:
        self.jobs = jobs
        self.users = users
        self.agents = agents

    async def page(
        self,
        org_id: uuid.UUID,
        agent_id: uuid.UUID | None,
        status: JobState | None,
        kind: str,
        before: str | None,
        limit: int,
    ) -> JobHistoryPage:
        cursor = self.cursor(before)
        servers = {agent.id: agent.name or agent.agent_id for agent in await self.agents.list_owned_by(org_id)}
        wanted = list(servers) if agent_id is None else [agent_id] if agent_id in servers else []
        found = await self.jobs.page_of(wanted, status, kind, cursor, limit + 1)
        shown = found[:limit]
        requesters = [job.user_id for job in shown if job.user_id]
        people = {person.id: person for person in await self.users.list_by_ids(requesters)}
        last = shown[-1] if len(found) > limit else None
        return JobHistoryPage(
            items=[
                JobHistoryResponse.of(job, servers.get(job.agent_id, ""), people.get(job.user_id or uuid.UUID(int=0)))
                for job in shown
            ],
            next_before=PageCursor(moment=last.created_at, key=str(last.id)).encoded() if last else None,
        )

    @staticmethod
    def cursor(before: str | None) -> PageCursor | None:
        cursor = PageCursor.after(before)
        if cursor is not None:
            try:
                uuid.UUID(cursor.key)
            except ValueError as unreadable:
                raise UnreadableCursorError(str(before)) from unreadable
        return cursor


class JobHistoryController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/jobs", tags=["jobs"])
        self.router.add_api_route("/history", self.history, methods=["GET"], response_model=JobHistoryPage)

    async def history(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        users: UserRepositoryDep,
        jobs: JobRepositoryDep,
        agents: JobAgentsDep,
        org_id: uuid.UUID,
        agent_id: uuid.UUID | None = None,
        status: JobState | None = None,
        kind: str = "",
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=HISTORY_MAX_PAGE)] = HISTORY_PAGE,
    ) -> JobHistoryPage:
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        return await JobHistory(jobs, users, agents).page(access.org_id, agent_id, status, kind, before, limit)
