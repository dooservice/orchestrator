"""Where results are read from: the consumer one orchestrator always had, or one replicas share."""

from __future__ import annotations

from collections.abc import AsyncIterator
import logging

from dooservice_transport.constants import RESULTS_STREAM
from nats.errors import TimeoutError as FetchTimeoutError
from nats.js.api import AckPolicy, ConsumerConfig, DeliverPolicy
from nats.js.errors import NotFoundError

from dooservice_orchestrator.modules.bus.ports import PullSubscription, Stream, StreamMessage, StreamSubscription

from .constants import (
    RESULTS_DURABLE_NAME,
    RESULTS_FETCH_BATCH,
    RESULTS_FETCH_WAIT_SECONDS,
    RESULTS_SHARED_DURABLE_NAME,
    RESULTS_SUBJECT,
)

log = logging.getLogger(__name__)


class PulledResults:
    """A pull consumer read as the stream of messages the listener walks."""

    def __init__(self, pull: PullSubscription) -> None:
        self.pull = pull

    @property
    def messages(self) -> AsyncIterator[StreamMessage]:
        return self.fetched()

    async def fetched(self) -> AsyncIterator[StreamMessage]:
        while True:
            try:
                batch = await self.pull.fetch(RESULTS_FETCH_BATCH, timeout=RESULTS_FETCH_WAIT_SECONDS)
            except FetchTimeoutError:
                continue
            for message in batch:
                yield message


class ResultsConsumers:
    """One orchestrator reads the push consumer it always had. Replicas share a pull consumer,
    which hands each result to one of them; a push consumer cannot be shared that way.

    Switching between the two hands over: the new consumer starts right after the last result
    the old one had acknowledged, and the old one is deleted, so nothing is read twice or
    skipped and turning the cluster off again goes back the same way.
    """

    def __init__(self, stream: Stream) -> None:
        self.stream = stream

    async def alone(self) -> StreamSubscription:
        start = await self.handover(RESULTS_SHARED_DURABLE_NAME, RESULTS_DURABLE_NAME)
        subscription = await self.stream.subscribe(
            RESULTS_SUBJECT, durable=RESULTS_DURABLE_NAME, stream=RESULTS_STREAM, config=start
        )
        await self.retire(RESULTS_SHARED_DURABLE_NAME, start)
        return subscription

    async def shared(self) -> StreamSubscription:
        start = await self.handover(RESULTS_DURABLE_NAME, RESULTS_SHARED_DURABLE_NAME)
        pull = await self.stream.pull_subscribe(
            RESULTS_SUBJECT,
            durable=RESULTS_SHARED_DURABLE_NAME,
            stream=RESULTS_STREAM,
            config=start or ConsumerConfig(ack_policy=AckPolicy.EXPLICIT),
        )
        await self.retire(RESULTS_DURABLE_NAME, start)
        return PulledResults(pull)

    async def exists(self, consumer: str) -> bool:
        try:
            await self.stream.consumer_info(RESULTS_STREAM, consumer)
        except NotFoundError:
            return False
        return True

    async def handover(self, old: str, new: str) -> ConsumerConfig | None:
        """Where `new` starts when it takes over from `old`; None when there is nothing to take
        over, because `new` exists already or `old` never did."""
        if await self.exists(new):
            return None
        try:
            info = await self.stream.consumer_info(RESULTS_STREAM, old)
        except NotFoundError:
            return None
        acknowledged = info.ack_floor.stream_seq if info.ack_floor and info.ack_floor.stream_seq else 0
        return ConsumerConfig(
            deliver_policy=DeliverPolicy.BY_START_SEQUENCE,
            opt_start_seq=acknowledged + 1,
            ack_policy=AckPolicy.EXPLICIT,
        )

    async def retire(self, old: str, handed_over: ConsumerConfig | None) -> None:
        if handed_over is None:
            return
        log.info("results are read from %s from sequence %s on", self.successor(old), handed_over.opt_start_seq)
        try:
            await self.stream.delete_consumer(RESULTS_STREAM, old)
        except NotFoundError:
            return

    @staticmethod
    def successor(old: str) -> str:
        return RESULTS_SHARED_DURABLE_NAME if old == RESULTS_DURABLE_NAME else RESULTS_DURABLE_NAME
