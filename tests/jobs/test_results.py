from __future__ import annotations

import uuid

from dooservice_transport.protocol.messages import JobCompleted, JobFailed, JobProgress
from fastapi import FastAPI
import pytest

from dooservice_orchestrator.modules.addons.reports import SubmoduleReports
from dooservice_orchestrator.modules.agents.releases.renewed_image import RenewedImage
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.jobs.models import JobModel
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.results import ResultsListener
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMessage, FakeOutcomes, FakeTransport


async def seed_job(factory: Factory) -> tuple[uuid.UUID, str]:
    agent = await factory.agent()
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent.id, None, "env.provision")
    return job_id, agent.agent_id


async def test_results_update_job_rows(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)

    progress = FakeMessage.of(
        f"results.{job_id}.{agent_id}.progress", JobProgress(job_id=str(job_id), stage="build", pct=10)
    )
    await listener.on_message(progress)
    assert progress.acked
    assert (await JobModel.get(id=job_id)).status == "running"

    completed = FakeMessage.of(f"results.{job_id}.{agent_id}.completed", JobCompleted(job_id=str(job_id), result={}))
    await listener.on_message(completed)
    assert (await JobModel.get(id=job_id)).status == "completed"

    late_progress = FakeMessage.of(
        f"results.{job_id}.{agent_id}.progress", JobProgress(job_id=str(job_id), stage="late", pct=99)
    )
    await listener.on_message(late_progress)
    assert (await JobModel.get(id=job_id)).status == "completed"


async def test_failed_result_records_error(app: FastAPI, factory: Factory, fake_transport: FakeTransport) -> None:
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)

    failed = FakeMessage.of(f"results.{job_id}.{agent_id}.failed", JobFailed(job_id=str(job_id), error="disk full"))
    await listener.on_message(failed)

    model = await JobModel.get(id=job_id)
    assert model.status == "failed"
    assert model.error == "disk full"
    assert (model.error_code, model.error_params) == ("", {})
    assert model.completed_at is not None


async def test_a_failure_keeps_the_code_and_params_its_agent_named(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)
    sent = b'{"job_id": "%s", "error": "no room", "code": "console_limit_reached", "params": {"limit": 3}}'

    await listener.on_message(FakeMessage.of(f"results.{job_id}.{agent_id}.failed", sent % str(job_id).encode()))

    model = await JobModel.get(id=job_id)
    assert (model.error, model.error_code, model.error_params) == ("no room", "console_limit_reached", {"limit": 3})


async def test_malformed_result_is_terminated_not_redelivered(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """An undecodable payload will never decode, so acking it away is not enough — it
    must be terminated. Leaving it unacked made JetStream redeliver it forever."""
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)
    broken = FakeMessage.of(f"results.{job_id}.{agent_id}.completed", b"garbage")

    await listener.on_message(broken)

    assert broken.termed
    assert not broken.acked
    assert not broken.naked


async def test_transient_failure_is_naked_for_redelivery(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database blip must not lose the result: the message goes back on the stream."""
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)

    async def explode(*args, **kwargs) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(JobRepository, "set_completed", explode)
    message = FakeMessage.of(f"results.{job_id}.{agent_id}.completed", JobCompleted(job_id=str(job_id), result={}))

    await listener.on_message(message)

    assert message.naked
    assert not message.acked
    assert not message.termed


async def test_a_result_from_another_agent_changes_nothing(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """An agent publishes only under its own id; a result for a job it was not given is not
    that job's, whatever the body says."""
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    given = await factory.agent()
    other = await factory.agent()
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, given.id, None, "env.provision")

    forged = FakeMessage.of(f"results.{job_id}.{other.agent_id}.completed", JobCompleted(job_id=str(job_id), result={}))
    await listener.on_message(forged)
    honest = FakeMessage.of(f"results.{job_id}.{given.agent_id}.completed", JobCompleted(job_id=str(job_id), result={}))
    await listener.on_message(honest)

    assert forged.termed
    assert honest.acked
    assert (await JobModel.get(id=job_id)).status == "completed"


async def test_a_result_for_a_job_nobody_recorded_is_dropped_not_retried(
    app: FastAPI, fake_transport: FakeTransport
) -> None:
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    stray = uuid.uuid4()

    message = FakeMessage.of(f"results.{stray}.someone.completed", JobCompleted(job_id=str(stray), result={}))
    await listener.on_message(message)

    assert message.termed
    assert not message.naked, "retried for ever, it used to fill the logs"


async def test_what_a_result_writes_is_there_before_the_job_reads_completed(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A screen reloads what the result wrote the moment it sees the job completed: if the
    job read completed first, that reload found the list as it was before."""
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, agent_id = await seed_job(factory)
    seen: list[str] = []

    async def hand_over(job, result) -> None:
        seen.append((await JobModel.get(id=job_id)).status)

    monkeypatch.setattr(listener, "hand_over", hand_over)
    message = FakeMessage.of(f"results.{job_id}.{agent_id}.completed", JobCompleted(job_id=str(job_id), result={}))

    await listener.on_message(message)

    assert seen == ["queued"], "still not completed while its result is being written"
    assert (await JobModel.get(id=job_id)).status == "completed"


async def test_a_job_keeps_where_it_is_and_its_sender_lists_it(
    app: FastAPI, client, factory: Factory, fake_transport: FakeTransport
) -> None:
    """Left in the background, a job is still followed from anywhere: its stage and
    percentage are kept, and the person who started it finds it among their open jobs."""
    user = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent(name="srv")
    agent_id = agent.agent_id
    job_id = uuid.uuid4()
    await JobRepository().record(job_id, agent.id, user.id, "env.provision")
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )

    await listener.on_message(
        FakeMessage.of(
            f"results.{job_id}.{agent_id}.progress", JobProgress(job_id=str(job_id), stage="Cloning repository", pct=45)
        )
    )
    listed = (await client.get("/api/v2/jobs")).json()

    assert [(one["kind"], one["stage"], one["pct"], one["agent_name"]) for one in listed] == [
        ("env.provision", "Cloning repository", 45, "srv")
    ]


async def test_a_result_acts_on_the_job_in_its_subject_never_the_one_in_its_body(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    """NATS checked the subject; the body is whatever the agent wrote. An agent finishing
    its own job while naming somebody else's must not finish theirs."""
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    own, agent_id = await seed_job(factory)
    theirs, _ = await seed_job(factory)

    forged = FakeMessage.of(f"results.{own}.{agent_id}.completed", JobCompleted(job_id=str(theirs), result={}))
    await listener.on_message(forged)

    assert forged.termed
    assert (await JobModel.get(id=theirs)).status == "queued"
    assert (await JobModel.get(id=own)).status == "queued"


async def test_a_result_without_the_agents_id_is_dropped(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    listener = ResultsListener(
        fake_transport,
        JobRepository(),
        AgentRepository(),
        reports=SubmoduleReports(),
        images=RenewedImage(),
        room=AgentCapacity(),
        outcomes=FakeOutcomes(),
    )
    job_id, _ = await seed_job(factory)

    old_shape = FakeMessage.of(f"results.{job_id}.completed", JobCompleted(job_id=str(job_id), result={}))
    await listener.on_message(old_shape)

    assert old_shape.termed
    assert (await JobModel.get(id=job_id)).status == "queued"
