"""Records session endings and publishes reported by agents.

A row is closed, and a publish kept, only when the agent in the subject carries that
session; NATS already limits agents to their own subjects, but the audit trail must not
be closable by anyone else.
"""

from __future__ import annotations

import logging
import uuid

from dooservice_transport.constants import CONSOLE_EVENTS
import msgspec

from dooservice_orchestrator.modules.bus.constants import ORCHESTRATOR_QUEUE
from dooservice_orchestrator.modules.bus.ports import JobTransport, Message
from dooservice_protocol import ConsoleEvent, ConsoleEventType

from .errors import ConsoleSessionNotFoundError
from .repository import ConsolePullRequestRepository, ConsoleSessionRepository

log = logging.getLogger(__name__)


class ConsoleEventListener:
    def __init__(
        self,
        transport: JobTransport,
        sessions: ConsoleSessionRepository,
        pull_requests: ConsolePullRequestRepository | None = None,
    ) -> None:
        self.transport = transport
        self.sessions = sessions
        self.pull_requests = pull_requests or ConsolePullRequestRepository()
        self.subscription = None

    async def start(self) -> None:
        self.subscription = await self.transport.nats_connection().subscribe(
            CONSOLE_EVENTS,
            queue=ORCHESTRATOR_QUEUE,
            cb=self.on_message,
        )
        log.info("console event listener started")

    async def stop(self) -> None:
        if self.subscription is not None:
            await self.subscription.unsubscribe()
            self.subscription = None

    async def on_message(self, message: Message) -> None:
        try:
            _, agent_id, session_id, _ = message.subject.split(".")
            event = msgspec.json.decode(message.data, type=ConsoleEvent)
            match event.type:
                case ConsoleEventType.ERROR:
                    await self.sessions.note_error(uuid.UUID(session_id), event.message, agent_id=agent_id)
                case ConsoleEventType.EXIT:
                    await self.sessions.end(uuid.UUID(session_id), event.reason, event.exit_code, agent_id=agent_id)
                case ConsoleEventType.PUBLISHED:
                    await self.published(agent_id, uuid.UUID(session_id), event)
        except Exception:
            log.exception("could not record console event on %s", message.subject)

    async def published(self, agent_id: str, session_id: uuid.UUID, event: ConsoleEvent) -> None:
        try:
            session = await self.sessions.get(session_id)
        except ConsoleSessionNotFoundError:
            log.warning("console %s: a publish for a session nobody opened", session_id)
            return
        if session.agent_id != agent_id:
            log.warning("console %s: a publish from %s, which does not carry it", session_id, agent_id)
            return
        for pull_request in event.pull_requests:
            await self.pull_requests.record(session, event.branch, pull_request)
