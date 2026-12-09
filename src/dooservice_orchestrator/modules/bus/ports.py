"""The bus as other modules see it: the transport, and the slice of the NATS client a listener
uses, so a test's fake is checked against it."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from typing import Protocol

from nats.js.api import ConsumerConfig, ConsumerInfo

from .constants import AGENT_QUERY_TIMEOUT_SECONDS
from .errors import BusDisconnectedError


class Message(Protocol):
    @property
    def subject(self) -> str: ...

    @property
    def data(self) -> bytes: ...


class StreamMessage(Message, Protocol):
    async def ack(self) -> None: ...

    async def nak(self) -> None: ...

    async def term(self) -> None: ...


class Subscription(Protocol):
    async def unsubscribe(self) -> None: ...


class StreamSubscription(Protocol):
    @property
    def messages(self) -> AsyncIterator[StreamMessage]: ...


class PullSubscription(Protocol):
    async def fetch(self, batch: int = 1, timeout: float | None = 5) -> Sequence[StreamMessage]: ...


class Subscriber(Protocol):
    async def subscribe(
        self, subject: str, *, queue: str = "", cb: Callable[[Message], Awaitable[None]]
    ) -> Subscription: ...


class Bucket(Protocol):
    """A NATS KV bucket: `create` and `update` with `last` are compare-and-set on a key."""

    async def create(self, key: str, value: bytes) -> int: ...

    async def update(self, key: str, value: bytes, last: int | None = None) -> int: ...

    async def delete(self, key: str, last: int | None = None) -> bool: ...


class Stream(Protocol):
    async def subscribe(
        self,
        subject: str,
        *,
        durable: str | None = None,
        stream: str | None = None,
        config: ConsumerConfig | None = None,
    ) -> StreamSubscription: ...

    async def pull_subscribe(
        self,
        subject: str,
        durable: str | None = None,
        stream: str | None = None,
        config: ConsumerConfig | None = None,
    ) -> PullSubscription: ...

    async def consumer_info(self, stream: str, consumer: str, timeout: float | None = None) -> ConsumerInfo: ...

    async def delete_consumer(self, stream: str, consumer: str) -> bool: ...

    async def key_value(self, bucket: str) -> Bucket: ...

    async def create_key_value(self, *, bucket: str, ttl: float, history: int) -> Bucket: ...


class JobTransport(Protocol):
    """A Protocol only so tests can inject a fake."""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def dispatch_to_agent(self, agent_id: str, kind: str, args: dict) -> str: ...

    async def request_agent(
        self, agent_id: str, kind: str, args: dict, timeout: int = AGENT_QUERY_TIMEOUT_SECONDS
    ) -> dict: ...

    def nats_connection(self) -> Subscriber: ...

    def jetstream(self) -> Stream: ...

    async def forget_agent(self, agent_id: str) -> None: ...

    def websocket_url(self) -> str: ...

    async def announce(self, subject: str, payload: bytes) -> None: ...

    def ready(self) -> bool: ...

    def unavailable(self) -> BusDisconnectedError: ...
