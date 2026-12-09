from __future__ import annotations

from typing import TYPE_CHECKING

from dooservice_transport.constants import JOBS_STREAM
from dooservice_transport.orchestrator import OrchestratorTransport
from nats.js.errors import NotFoundError

from .constants import AGENT_CONSUMER, AGENT_QUERY_TIMEOUT_SECONDS
from .errors import BusDisconnectedError
from .ports import Stream, Subscriber

if TYPE_CHECKING:
    from dooservice_orchestrator.modules.nats_identity.api import NatsConfig


class NatsJobTransport:
    name = "nats"

    def __init__(self, config: NatsConfig) -> None:
        self.config = config
        self.inner = OrchestratorTransport(
            nats_url=config.url,
            nats_ws_url=config.ws_url,
            creds_path=config.creds_path,
        )

    async def connect(self) -> None:
        await self.inner.connect()

    async def close(self) -> None:
        await self.inner.close()

    async def dispatch_to_agent(self, agent_id: str, kind: str, args: dict) -> str:
        return await self.inner.dispatch_to_agent(agent_id, kind, args)

    async def request_agent(
        self, agent_id: str, kind: str, args: dict, timeout: int = AGENT_QUERY_TIMEOUT_SECONDS
    ) -> dict:
        return await self.inner.request_agent(agent_id, kind, args, timeout=timeout)

    def nats_connection(self) -> Subscriber:
        assert self.inner.nc is not None
        return self.inner.nc

    def jetstream(self) -> Stream:
        assert self.inner.js is not None
        return self.inner.js

    async def forget_agent(self, agent_id: str) -> None:
        """Drops the removed server's queue, so a reclaimed machine binds a fresh one
        instead of competing with the old connection for it."""
        assert self.inner.js is not None
        try:
            await self.inner.js.delete_consumer(JOBS_STREAM, AGENT_CONSUMER.format(agent_id=agent_id))
        except NotFoundError:
            return

    def websocket_url(self) -> str:
        return self.config.ws_url

    async def announce(self, subject: str, payload: bytes) -> None:
        """Core NATS, no stream: whoever is not listening at that moment does not need it."""
        if self.ready():
            assert self.inner.nc is not None
            await self.inner.nc.publish(subject, payload)

    def ready(self) -> bool:
        return self.inner.nc is not None and self.inner.nc.is_connected

    def unavailable(self) -> BusDisconnectedError:
        return BusDisconnectedError()
