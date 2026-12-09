from __future__ import annotations

from collections.abc import Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.bus.ports import JobTransport

from .config import ClusterConfig
from .kv import NatsLeaseStore
from .leadership import LeaseLeadership, SoleReplica
from .ports import Leadership


class ClusterModule(Module):
    """Which replica leads the periodic work. Off, this process leads alone and NATS KV is not
    touched; on, the replicas elect one through a lease in NATS KV."""

    name = "cluster"
    provides = (Leadership,)
    config_sections = (ClusterConfig,)

    def __init__(self) -> None:
        self.leadership: LeaseLeadership | SoleReplica = SoleReplica()

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config).section(ClusterConfig)
        if config.enabled:
            store = NatsLeaseStore(ports.get(JobTransport), config.leader_bucket, config.lease_seconds)
            self.leadership = LeaseLeadership(store, config.replica_name(), config.lease_seconds)
        ports.provide(Leadership, self.leadership)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (self.leadership,) if isinstance(self.leadership, LeaseLeadership) else ()
