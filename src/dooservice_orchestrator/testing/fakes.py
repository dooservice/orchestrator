from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
import re
import uuid

from dooservice_transport.errors import AgentError
from dooservice_transport.protocol.messages import AgentHeartbeat
import msgspec
import nats.errors
from nats.js.api import ConsumerConfig, ConsumerInfo, SequenceInfo
from nats.js.errors import BucketNotFoundError, KeyWrongLastSequenceError, NotFoundError

from dooservice_orchestrator.modules.bus.errors import BusDisconnectedError
from dooservice_orchestrator.modules.bus.ports import Message, StreamMessage
from dooservice_orchestrator.modules.jobs.domain import Job


class FakeSubscription:
    async def unsubscribe(self) -> None:
        return None


class FakeStreamSubscription:
    @property
    def messages(self) -> AsyncIterator[StreamMessage]:
        return self.nothing()

    async def nothing(self) -> AsyncIterator[StreamMessage]:
        for message in ():
            yield message


class FakeNatsConnection:
    def __init__(self) -> None:
        self.subscriptions: list[str] = []
        self.queues: dict[str, str] = {}
        self.is_connected = True

    async def subscribe(
        self, subject: str, *, queue: str = "", cb: Callable[[Message], Awaitable[None]]
    ) -> FakeSubscription:
        self.subscriptions.append(subject)
        self.queues[subject] = queue
        return FakeSubscription()


class FakePullSubscription:
    async def fetch(self, batch: int = 1, timeout: float | None = 5) -> list[StreamMessage]:
        return []


class FakeBucket:
    """A KV bucket as NATS keeps one: every write takes the stream's next sequence, `create`
    fails on a live key and `update` on a key whose last revision is another. `expire` is the
    bucket's TTL passing over a key."""

    def __init__(self, ttl: float = 0.0) -> None:
        self.ttl = ttl
        self.sequence = 0
        self.entries: dict[str, tuple[int, bytes]] = {}

    def written(self, key: str, value: bytes) -> int:
        self.sequence += 1
        self.entries[key] = (self.sequence, value)
        return self.sequence

    async def create(self, key: str, value: bytes) -> int:
        if key in self.entries:
            raise KeyWrongLastSequenceError()
        return self.written(key, value)

    async def update(self, key: str, value: bytes, last: int | None = None) -> int:
        if key not in self.entries or self.entries[key][0] != last:
            raise KeyWrongLastSequenceError()
        return self.written(key, value)

    async def delete(self, key: str, last: int | None = None) -> bool:
        if last is not None and (key not in self.entries or self.entries[key][0] != last):
            raise KeyWrongLastSequenceError()
        self.entries.pop(key, None)
        return True

    def expire(self, key: str) -> None:
        self.entries.pop(key, None)


class FakeJetStream:
    """Durable consumers are kept by name with the config they were created with and how far
    they were acknowledged; `acknowledged` sets that, as a consumer that read the stream would."""

    def __init__(self) -> None:
        self.subscriptions: list[str] = []
        self.buckets: dict[str, FakeBucket] = {}
        self.consumers: dict[str, ConsumerInfo] = {}

    def created(self, durable: str | None, stream: str | None, config: ConsumerConfig | None) -> None:
        if durable and durable not in self.consumers:
            self.consumers[durable] = ConsumerInfo(
                name=durable,
                stream_name=stream or "",
                config=config or ConsumerConfig(),
                created=datetime.now(UTC),
                ack_floor=SequenceInfo(consumer_seq=0, stream_seq=0),
            )

    def acknowledged(self, durable: str, stream_seq: int) -> None:
        self.consumers[durable].ack_floor = SequenceInfo(consumer_seq=stream_seq, stream_seq=stream_seq)

    async def pull_subscribe(
        self,
        subject: str,
        durable: str | None = None,
        stream: str | None = None,
        config: ConsumerConfig | None = None,
    ) -> FakePullSubscription:
        self.subscriptions.append(subject)
        self.created(durable, stream, config)
        return FakePullSubscription()

    async def consumer_info(self, stream: str, consumer: str, timeout: float | None = None) -> ConsumerInfo:
        if consumer not in self.consumers:
            raise NotFoundError()
        return self.consumers[consumer]

    async def delete_consumer(self, stream: str, consumer: str) -> bool:
        if self.consumers.pop(consumer, None) is None:
            raise NotFoundError()
        return True

    async def key_value(self, bucket: str) -> FakeBucket:
        if bucket not in self.buckets:
            raise BucketNotFoundError()
        return self.buckets[bucket]

    async def create_key_value(self, *, bucket: str, ttl: float, history: int) -> FakeBucket:
        return self.buckets.setdefault(bucket, FakeBucket(ttl))

    async def subscribe(
        self,
        subject: str,
        *,
        durable: str | None = None,
        stream: str | None = None,
        config: ConsumerConfig | None = None,
    ) -> FakeStreamSubscription:
        self.subscriptions.append(subject)
        self.created(durable, stream, config)
        return FakeStreamSubscription()


@dataclass
class FakeMessage:
    """A message as it reaches a listener, with the JetStream disposition it was given:
    ack keeps it off the stream, term drops it for good, nak asks for redelivery."""

    subject: str
    data: bytes
    acked: bool = False
    termed: bool = False
    naked: bool = False

    @classmethod
    def of(cls, subject: str, payload: msgspec.Struct | bytes) -> FakeMessage:
        return cls(subject, payload if isinstance(payload, bytes) else msgspec.json.encode(payload))

    async def ack(self) -> None:
        self.acked = True

    async def term(self) -> None:
        self.termed = True

    async def nak(self) -> None:
        self.naked = True


class FakeUsage:
    """Usage a heartbeat carries goes nowhere: these tests look at the server, not its figures."""

    async def record(self, heartbeat: AgentHeartbeat, agent_pk: uuid.UUID) -> None:
        return None


class FakeOrgResources:
    """An organization holding nothing, so it can always be closed."""

    async def has_resources(self, org_id: uuid.UUID) -> bool:
        return False


class FakeOutcomes:
    """A settled job changes nothing beyond its own row: these tests look at the job."""

    async def settled(self, job: Job, result: dict | None) -> None:
        return None


class FakeMailer:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, html: str) -> None:
        self.messages.append((to, subject, html))

    def last_code(self) -> str:
        html = self.messages[-1][2]
        digits = re.findall(r">\s*(\d)\s*<", html)
        assert len(digits) == 6, "no OTP code found in last email"
        return "".join(digits)


class FakeTransport:
    """Records every dispatch and answers agent queries with scripted replies.

    Script a reply with `replies[kind] = {...}`; script a failure with
    `errors[kind] = AgentError("boom")` or `offline = True` for NoResponders.
    """

    name = "nats"

    def __init__(self) -> None:
        self.connected = False
        self.dispatches: list[tuple[str, str, dict]] = []
        self.requests: list[tuple[str, str, dict]] = []
        self.replies: dict[str, dict] = {}
        self.errors: dict[str, Exception] = {}
        self.offline = False
        self.connection = FakeNatsConnection()
        self.stream = FakeJetStream()
        self.ws_url = "ws://fake:9222"
        self.forgotten_agents: list[str] = []
        self.announcements: list[tuple[str, bytes]] = []

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def dispatch_to_agent(self, agent_id: str, kind: str, args: dict) -> str:
        if self.offline:
            raise nats.errors.NoRespondersError
        if kind in self.errors:
            raise self.errors[kind]
        self.dispatches.append((agent_id, kind, args))
        return str(uuid.uuid4())

    async def request_agent(self, agent_id: str, kind: str, args: dict, timeout: int = 30) -> dict:
        if self.offline:
            raise nats.errors.NoRespondersError
        if kind in self.errors:
            raise self.errors[kind]
        self.requests.append((agent_id, kind, args))
        reply = self.replies.get(kind)
        if reply is None:
            raise AgentError(f"no scripted reply for {kind}")
        return reply

    def nats_connection(self) -> FakeNatsConnection:
        return self.connection

    async def forget_agent(self, agent_id: str) -> None:
        self.forgotten_agents.append(agent_id)

    def jetstream(self) -> FakeJetStream:
        return self.stream

    def websocket_url(self) -> str:
        return self.ws_url

    async def announce(self, subject: str, payload: bytes) -> None:
        self.announcements.append((subject, payload))

    def ready(self) -> bool:
        return self.connection.is_connected

    def unavailable(self) -> BusDisconnectedError:
        return BusDisconnectedError()
