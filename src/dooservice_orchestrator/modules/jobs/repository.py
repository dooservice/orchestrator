from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.paging import PageCursor
from tortoise.expressions import Q

from dooservice_protocol import JobState
from dooservice_protocol.jobs import JobKind

from .constants import BUSY_SECONDS, FINISHED_JOBS_KEPT_DAYS, FINISHED_SHOWN_SECONDS
from .domain import Job, JobId
from .errors import JobNotFoundError
from .models import JobModel


class JobRepository:
    async def record(
        self,
        job_id: JobId,
        agent_id: uuid.UUID,
        user_id: uuid.UUID | None,
        kind: str,
        environment_id: str = "",
        commit: str = "",
    ) -> None:
        await JobModel.create(
            id=job_id, agent_id=agent_id, user_id=user_id, kind=kind, environment_id=environment_id, commit=commit
        )

    async def get(self, job_id: JobId) -> Job:
        model = await JobModel.get_or_none(id=job_id)
        if model is None:
            raise JobNotFoundError(str(job_id))
        return model.to_struct()

    async def find(self, job_id: JobId) -> Job | None:
        model = await JobModel.get_or_none(id=job_id)
        return model.to_struct() if model else None

    async def forget_server(self, agent_pk: uuid.UUID) -> None:
        """A removed server's history goes with it."""
        await JobModel.filter(agent_id=agent_pk).delete()

    async def counts_between(self, agent_pks: list[uuid.UUID], since: datetime, until: datetime) -> tuple[int, int]:
        """How many jobs these servers were sent in the period, and how many of them failed."""
        period = JobModel.filter(agent_id__in=agent_pks, created_at__gte=since, created_at__lt=until)
        return await period.count(), await period.filter(status=str(JobState.FAILED)).count()

    async def set_running(self, job_id: JobId, stage: str = "", pct: int = 0) -> None:
        """A late progress never reopens a job."""
        await JobModel.filter(id=job_id, status__not_in=[str(JobState.COMPLETED), str(JobState.FAILED)]).update(
            status=str(JobState.RUNNING), stage=stage[:255], pct=max(0, min(pct, 100))
        )

    @staticmethod
    async def environments_completed(kind: JobKind) -> set[str]:
        rows = await JobModel.filter(kind=str(kind), status=str(JobState.COMPLETED)).exclude(environment_id="")
        return {row.environment_id for row in rows}

    async def prune(self) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=FINISHED_JOBS_KEPT_DAYS)
        return await JobModel.filter(
            status__in=[str(JobState.COMPLETED), str(JobState.FAILED)], created_at__lt=cutoff
        ).delete()

    async def open_for(self, user_id: uuid.UUID) -> list[Job]:
        """Running is bounded to a day: a job whose result never came back is not running."""
        now = datetime.now(UTC)
        models = await JobModel.filter(user_id=user_id, created_at__gte=now - timedelta(days=1)).order_by("-created_at")
        open_jobs = [model.to_struct() for model in models]
        return [
            job
            for job in open_jobs
            if job.status in (JobState.QUEUED, JobState.RUNNING)
            or (job.completed_at is not None and now - job.completed_at < timedelta(seconds=FINISHED_SHOWN_SECONDS))
        ]

    async def page_of(
        self,
        agent_ids: list[uuid.UUID],
        status: JobState | None,
        kind: str,
        cursor: PageCursor | None,
        limit: int,
    ) -> list[Job]:
        """Newest first, `limit` of them, all after `cursor` when one is given."""
        query = JobModel.filter(agent_id__in=agent_ids or [uuid.UUID(int=0)])
        if status is not None:
            query = query.filter(status=str(status))
        if kind:
            query = query.filter(kind=kind)
        if cursor is not None:
            query = query.filter(
                Q(created_at__lt=cursor.moment) | Q(created_at=cursor.moment, id__lt=uuid.UUID(cursor.key))
            )
        return [model.to_struct() for model in await query.order_by("-created_at", "-id").limit(limit)]

    async def requested_since(self, agent_id: uuid.UUID, kind: str, since: timedelta) -> Job | None:
        model = (
            await JobModel.filter(agent_id=agent_id, kind=kind, created_at__gte=datetime.now(UTC) - since)
            .exclude(status=str(JobState.FAILED))
            .order_by("-created_at")
            .first()
        )
        return model.to_struct() if model else None

    async def unfinished_on(self, agent_id: uuid.UUID) -> list[Job]:
        """An update request is left out: it ends as soon as the agent has handed it on."""
        models = (
            await JobModel.filter(
                agent_id=agent_id,
                status__in=[str(JobState.QUEUED), str(JobState.RUNNING)],
                created_at__gte=datetime.now(UTC) - timedelta(days=1),
            )
            .exclude(kind=str(JobKind.AGENT_UPDATE))
            .order_by("created_at")
        )
        return [model.to_struct() for model in models]

    async def unfinished(self, job_ids: list[uuid.UUID]) -> int:
        """How many of these jobs are still queued or running, of those sent recently enough to be."""
        if not job_ids:
            return 0
        return await JobModel.filter(
            id__in=job_ids,
            status__in=[str(JobState.QUEUED), str(JobState.RUNNING)],
            created_at__gte=datetime.now(UTC) - timedelta(seconds=BUSY_SECONDS),
        ).count()

    async def busy_on(self, environment_id: str, kinds: list[str]) -> Job | None:
        model = (
            await JobModel.filter(
                environment_id=environment_id,
                kind__in=kinds,
                status__in=[str(JobState.QUEUED), str(JobState.RUNNING)],
                created_at__gte=datetime.now(UTC) - timedelta(seconds=BUSY_SECONDS),
            )
            .order_by("-created_at")
            .first()
        )
        return model.to_struct() if model else None

    async def unfinished_for(self, environment_id: str, kind: str, commit: str) -> Job | None:
        model = await JobModel.filter(
            environment_id=environment_id,
            kind=kind,
            commit=commit,
            status__in=[str(JobState.QUEUED), str(JobState.RUNNING)],
            created_at__gte=datetime.now(UTC) - timedelta(seconds=BUSY_SECONDS),
        ).first()
        return model.to_struct() if model else None

    async def sent_for(self, environment_id: str, kind: str, commit: str) -> bool:
        return (
            await JobModel.filter(environment_id=environment_id, kind=kind, commit=commit)
            .exclude(status=str(JobState.FAILED))
            .exists()
        )

    async def last_failed_on(self, environment_id: str) -> Job | None:
        model = (
            await JobModel.filter(environment_id=environment_id, status=str(JobState.FAILED))
            .order_by("-created_at")
            .first()
        )
        return model.to_struct() if model else None

    async def fail_if_running(self, job_id: JobId, error: str, code: str = "") -> bool:
        """False when its result arrived meanwhile."""
        return (
            await JobModel.filter(id=job_id, status=str(JobState.RUNNING)).update(
                status=str(JobState.FAILED), error=error, error_code=code, completed_at=datetime.now(UTC)
            )
            > 0
        )

    async def set_completed(self, job_id: JobId) -> None:
        await JobModel.filter(id=job_id).update(status=str(JobState.COMPLETED), completed_at=datetime.now(UTC))

    async def set_failed(
        self, job_id: JobId, error: str, code: str = "", params: dict[str, str | int] | None = None
    ) -> None:
        await JobModel.filter(id=job_id).update(
            status=str(JobState.FAILED),
            error=error,
            error_code=code,
            error_params=params or {},
            completed_at=datetime.now(UTC),
        )
