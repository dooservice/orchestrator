from __future__ import annotations

import asyncio
import logging
import uuid

from dooservice_kernel.events import Events
from dooservice_kernel.http import job_id_var
from dooservice_transport.protocol.messages import JobCompleted, JobFailed, JobProgress
import msgspec

from dooservice_orchestrator.modules.bus.ports import JobTransport, StreamMessage, StreamSubscription
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_protocol import JobResult, JobState
from dooservice_protocol.jobs import JobKind

from .constants import BRINGS_CODE, RESULT_SUBJECT_TOKENS
from .consumers import ResultsConsumers
from .domain import Job
from .errors import JobNotFoundError, ResultNamesAnotherJobError
from .events import JobChanged
from .failures import FailedCreations
from .ports import CreationRoom, JobAgents, JobOutcomePort, RenewedImagePort, SubmoduleReportsPort
from .repository import JobRepository

log = logging.getLogger(__name__)


class ResultsListener:
    """Maps job results to job rows.

    An undecodable payload is terminated, since redelivery would replay the failure; a
    transient failure is naked so the result is not lost; only a processed message is acked.

    A result is believed only from the agent given the job: NATS lets an agent publish only
    under its own id. The job acted on is the one in the subject, which NATS checked, never
    the one in the body; a mismatch, an unrecorded job or a subject without the agent's id
    is dropped.
    """

    def __init__(
        self,
        transport: JobTransport,
        jobs: JobRepository,
        agents: JobAgents,
        domains: PlatformDomainsPort | None = None,
        *,
        outcomes: JobOutcomePort,
        reports: SubmoduleReportsPort,
        images: RenewedImagePort,
        room: CreationRoom,
        events: Events | None = None,
        shared: bool = False,
    ) -> None:
        self.transport = transport
        self.events = events
        self.outcomes = outcomes
        self.jobs = jobs
        self.agents = agents
        self.reports = reports
        self.images = images
        self.failures = FailedCreations(domains, room)
        self.shared = shared
        self.task: asyncio.Task | None = None

    async def start(self) -> None:
        """Replicas share one consumer, so each result is handled by one of them."""
        consumers = ResultsConsumers(self.transport.jetstream())
        subscription = await (consumers.shared() if self.shared else consumers.alone())
        self.task = asyncio.create_task(self.listen(subscription))
        log.info("results listener started")

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            self.task = None

    async def hand_over(self, job_id: uuid.UUID, result: dict) -> None:
        """Runs before the job is marked completed: a screen that sees it completed reloads
        what the result wrote."""
        job = await self.jobs.get(job_id)
        if job.kind in BRINGS_CODE:
            await self.reports.take(job.environment_id or str(result.get("environment_id", "")), result)
        if job.kind == JobKind.ENV_RENEW_IMAGE:
            await self.images.take(job.agent_id, result)

    async def announce(self, job: Job) -> None:
        if self.events is not None:
            await self.events.publish(JobChanged(job.id, job.agent_id, str(job.status), job.environment_id))

    async def started(self, job_id: uuid.UUID, progress: JobProgress) -> None:
        """Only the first step is announced: the page following the job hears the rest itself."""
        was_queued = (await self.jobs.get(job_id)).status is JobState.QUEUED
        await self.jobs.set_running(job_id, progress.stage, progress.pct)
        if was_queued:
            await self.announce(await self.jobs.get(job_id))

    async def record_failure(self, job_id: uuid.UUID, failed: JobFailed) -> None:
        """An agent older than failure codes leaves the code and params empty."""
        await self.jobs.set_failed(job_id, failed.error, failed.code, failed.params)

    async def job_of(self, subject: str) -> uuid.UUID | None:
        parts = subject.split(".")
        if len(parts) != RESULT_SUBJECT_TOKENS:
            log.warning("dropped a result on %s, which does not name the agent that sent it", subject)
            return None
        try:
            job = await self.jobs.get(uuid.UUID(parts[1]))
        except (ValueError, JobNotFoundError):
            log.warning("dropped a result on %s for a job nobody recorded", subject)
            return None
        if (await self.agents.get(job.agent_id)).agent_id != parts[2]:
            log.warning("dropped a result on %s from an agent that was not given the job", subject)
            return None
        return job.id

    async def listen(self, subscription: StreamSubscription) -> None:
        async for message in subscription.messages:
            await self.on_message(message)

    @staticmethod
    def ensure_same_job(job_id: uuid.UUID, named: str) -> None:
        if uuid.UUID(named) != job_id:
            raise ResultNamesAnotherJobError(named)

    async def on_message(self, message: StreamMessage) -> None:
        job_id = await self.job_of(message.subject)
        if job_id is None:
            await message.term()
            return
        job_id_var.set(str(job_id))
        try:
            match JobResult(message.subject.rsplit(".", maxsplit=1)[-1]):
                case JobResult.COMPLETED:
                    completed = msgspec.json.decode(message.data, type=JobCompleted)
                    self.ensure_same_job(job_id, completed.job_id)
                    await self.hand_over(job_id, completed.result)
                    await self.jobs.set_completed(job_id)
                    settled = await self.jobs.get(job_id)
                    await self.outcomes.settled(settled, completed.result)
                    await self.announce(settled)
                case JobResult.FAILED:
                    failed = msgspec.json.decode(message.data, type=JobFailed)
                    self.ensure_same_job(job_id, failed.job_id)
                    await self.record_failure(job_id, failed)
                    settled = await self.jobs.get(job_id)
                    await self.failures.withdraw(settled)
                    await self.outcomes.settled(settled, None)
                    await self.announce(settled)
                case JobResult.PROGRESS:
                    progress = msgspec.json.decode(message.data, type=JobProgress)
                    self.ensure_same_job(job_id, progress.job_id)
                    await self.started(job_id, progress)
        except (msgspec.DecodeError, msgspec.ValidationError, ValueError):
            log.exception("discarding undecodable result message on %s", message.subject)
            await message.term()
        except Exception:
            log.exception("failed to process result message on %s", message.subject)
            await message.nak()
        else:
            await message.ack()
