"""A production session reads only until the full backup it starts on opening completes;
then the server is told it may write until the session ends. A failed backup keeps it
read only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import uuid

from dooservice_models.constants import CONSOLE_MAX_SECONDS
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import JobKind, JobState

from .audit_models import ConsoleChangeGrantModel, GrantState
from .constants import BACKUP_DESCRIPTION
from .domain import ConsoleSession
from .repository import ConsoleSessionRepository

log = logging.getLogger(__name__)


class ProductionConsoleBackup:
    def __init__(self, transport: JobTransport, dispatcher: JobDispatcher) -> None:
        self.transport = transport
        self.dispatcher = dispatcher
        self.jobs = JobRepository()
        self.sessions = ConsoleSessionRepository()

    async def begin(self, access: ProjectAccess, session: ConsoleSession) -> None:
        job_id = await self.dispatcher.dispatch(
            access.agent_pk,
            access.agent_id,
            str(JobKind.BACKUP_CREATE),
            {"environment_id": session.environment_id, "backup_type": "full", "description": BACKUP_DESCRIPTION},
            access.user_id,
        )
        await ConsoleChangeGrantModel.create(
            session_id=session.id, reason="", backup_job_id=job_id, created_by=access.user_id
        )

    @staticmethod
    async def current(session_id: uuid.UUID) -> ConsoleChangeGrantModel | None:
        return await ConsoleChangeGrantModel.filter(session_id=session_id).order_by("-created_at").first()

    async def settled(self, job_id: uuid.UUID) -> None:
        grant = await ConsoleChangeGrantModel.get_or_none(backup_job_id=job_id, state=GrantState.BACKING_UP)
        if grant is not None:
            await self.advance(grant)

    async def sweep(self) -> None:
        for grant in await ConsoleChangeGrantModel.filter(state__in=[GrantState.BACKING_UP, GrantState.ACTIVE]):
            try:
                await self.advance(grant)
            except Exception:
                log.exception("could not advance the backup of console session %s", grant.session_id)

    async def advance(self, grant: ConsoleChangeGrantModel) -> None:
        session = await self.sessions.get(grant.session_id)
        if grant.state == GrantState.ACTIVE:
            if not session.open:
                await self.tell_agent(session.agent_id, grant.session_id, 0)
                grant.state = GrantState.ENDED
                await grant.save()
            return
        job = await self.jobs.get(grant.backup_job_id)
        if job.status == JobState.FAILED or not session.open:
            grant.state = GrantState.FAILED
            await grant.save()
        elif job.status == JobState.COMPLETED:
            grant.ready_at = datetime.now(UTC)
            grant.until = session.started_at + timedelta(seconds=CONSOLE_MAX_SECONDS)
            await self.tell_agent(session.agent_id, grant.session_id, grant.until.timestamp())
            grant.state = GrantState.ACTIVE
            await grant.save()

    async def tell_agent(self, agent_id: str, session_id: uuid.UUID, until: float) -> None:
        await self.transport.request_agent(
            agent_id, str(JobKind.CONSOLE_ALLOW_CHANGES), {"session_id": str(session_id), "until": until}
        )
