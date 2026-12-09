"""What agents send is handled once across replicas: core NATS through a queue group,
results through a consumer the replicas share."""

from __future__ import annotations

from dooservice_transport.constants import CONSOLE_EVENTS
from nats.js.api import DeliverPolicy

from dooservice_orchestrator.modules.agents.constants import HEARTBEAT_SUBJECT
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.constants import ORCHESTRATOR_QUEUE
from dooservice_orchestrator.modules.console.listener import ConsoleEventListener
from dooservice_orchestrator.modules.console.repository import ConsoleSessionRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains
from dooservice_orchestrator.modules.jobs.constants import RESULTS_DURABLE_NAME, RESULTS_SHARED_DURABLE_NAME
from dooservice_orchestrator.modules.jobs.consumers import ResultsConsumers
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.fakes import FakeJetStream, FakeTransport, FakeUsage


async def test_heartbeats_and_console_events_are_heard_in_one_queue_group() -> None:
    transport = FakeTransport()

    heartbeats = HeartbeatListener(
        transport, AgentRepository(), FakeUsage(), NullPlatformDomains(), room=AgentCapacity()
    )
    await heartbeats.start()
    await ConsoleEventListener(transport, ConsoleSessionRepository()).start()

    assert transport.connection.queues == {HEARTBEAT_SUBJECT: ORCHESTRATOR_QUEUE, CONSOLE_EVENTS: ORCHESTRATOR_QUEUE}


async def test_a_lone_orchestrator_keeps_the_consumer_it_always_had() -> None:
    stream = FakeJetStream()

    await ResultsConsumers(stream).alone()

    assert list(stream.consumers) == [RESULTS_DURABLE_NAME]
    assert stream.consumers[RESULTS_DURABLE_NAME].config.opt_start_seq is None, "created as before"


async def test_replicas_take_over_after_the_last_result_the_lone_consumer_acknowledged() -> None:
    stream = FakeJetStream()
    await ResultsConsumers(stream).alone()
    stream.acknowledged(RESULTS_DURABLE_NAME, 41)

    await ResultsConsumers(stream).shared()
    await ResultsConsumers(stream).shared()

    assert list(stream.consumers) == [RESULTS_SHARED_DURABLE_NAME], "the old consumer is gone"
    shared = stream.consumers[RESULTS_SHARED_DURABLE_NAME].config
    assert (shared.deliver_policy, shared.opt_start_seq) == (DeliverPolicy.BY_START_SEQUENCE, 42)


async def test_turning_the_cluster_off_hands_the_results_back_the_same_way() -> None:
    stream = FakeJetStream()
    await ResultsConsumers(stream).shared()
    stream.acknowledged(RESULTS_SHARED_DURABLE_NAME, 99)

    await ResultsConsumers(stream).alone()

    assert list(stream.consumers) == [RESULTS_DURABLE_NAME]
    assert stream.consumers[RESULTS_DURABLE_NAME].config.opt_start_seq == 100
