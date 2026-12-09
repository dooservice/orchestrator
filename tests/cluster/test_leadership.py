"""One replica leads the periodic work: a lease in NATS KV, here over an in-memory bucket."""

from __future__ import annotations

from dooservice_kernel.periodic import Periodic
import msgspec
import pytest

from dooservice_orchestrator.modules.cluster.config import ClusterConfig
from dooservice_orchestrator.modules.cluster.constants import LEADER_BUCKET, LEADER_KEY
from dooservice_orchestrator.modules.cluster.domain import EveryReplica
from dooservice_orchestrator.modules.cluster.errors import InvalidBucketNameError, LeaseUnreachableError
from dooservice_orchestrator.modules.cluster.gate import LeaderOnly
from dooservice_orchestrator.modules.cluster.kv import NatsLeaseStore
from dooservice_orchestrator.modules.cluster.leadership import LeaseLeadership
from dooservice_orchestrator.testing.fakes import FakeTransport

LEASE = 15


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Replicas:
    """Two replicas sharing one NATS, each with its own view of the lease."""

    def __init__(self) -> None:
        self.transport = FakeTransport()
        self.clock = Clock()
        self.first = self.replica("orchestrator-1")
        self.second = self.replica("orchestrator-2")

    def replica(self, name: str) -> LeaseLeadership:
        return LeaseLeadership(NatsLeaseStore(self.transport, LEADER_BUCKET, LEASE), name, LEASE, clock=self.clock)

    def lease_expires(self) -> None:
        self.transport.stream.buckets[LEADER_BUCKET].expire(LEADER_KEY)


class Leading:
    def __init__(self, leading: bool) -> None:
        self.answer = leading

    def leading(self) -> bool:
        return self.answer

    def shared(self) -> bool:
        return True


class Counted:
    def __init__(self) -> None:
        self.runs = 0

    async def work(self) -> None:
        self.runs += 1


async def test_only_the_replica_that_took_the_lease_leads() -> None:
    replicas = Replicas()
    await replicas.first.store.prepare()

    await replicas.first.turn()
    await replicas.second.turn()

    assert (replicas.first.leading(), replicas.second.leading()) == (True, False)
    await replicas.first.turn()
    assert replicas.first.leading(), "renewing keeps it"


async def test_the_lease_passes_to_another_replica_when_the_leader_goes_quiet() -> None:
    replicas = Replicas()
    await replicas.first.store.prepare()
    await replicas.first.turn()

    replicas.clock.now += LEASE * 2 / 3
    assert not replicas.first.leading(), "stops acting before its lease can expire"
    await replicas.second.turn()
    assert not replicas.second.leading(), "the lease has not expired yet"

    replicas.lease_expires()
    await replicas.second.turn()
    await replicas.first.turn()

    assert (replicas.first.leading(), replicas.second.leading()) == (False, True)


async def test_a_clean_stop_hands_the_lease_over_at_once() -> None:
    replicas = Replicas()
    await replicas.first.store.prepare()
    await replicas.first.turn()

    await replicas.first.stop()
    await replicas.second.turn()

    assert (replicas.first.leading(), replicas.second.leading()) == (False, True)


async def test_periodic_work_runs_only_while_leading(client) -> None:
    counted = Counted()
    leadership = Leading(False)
    gated = LeaderOnly(Periodic("sweep", counted.work, every=60), leadership)

    await gated.periodic.run_once()
    leadership.answer = True
    await gated.periodic.run_once()

    assert counted.runs == 1


def test_work_of_every_replica_is_not_held_to_the_leader() -> None:
    class CacheRefresh(EveryReplica, Periodic):
        pass

    refresh = CacheRefresh("refresh", Counted().work, every=60)
    sweep = Periodic("sweep", Counted().work, every=60)

    assert LeaderOnly.around(refresh, Leading(False)) is refresh
    assert isinstance(LeaderOnly.around(sweep, Leading(False)), LeaderOnly)


def test_a_bucket_name_nats_would_refuse_stops_the_config() -> None:
    with pytest.raises(msgspec.ValidationError):
        msgspec.convert({"enabled": True, "leader_bucket": "leader.bucket"}, ClusterConfig)
    with pytest.raises(InvalidBucketNameError):
        ClusterConfig(leader_bucket="")
    assert ClusterConfig(enabled=True).buckets() == [LEADER_BUCKET]
    assert ClusterConfig().buckets() == []


class Unwritable:
    async def prepare(self) -> None:
        return None

    async def take(self, holder: str) -> int:
        raise TimeoutError

    async def renew(self, holder: str, revision: int) -> int:
        raise TimeoutError

    async def release(self, revision: int) -> None:
        return None


async def test_a_replica_that_cannot_write_the_lease_refuses_to_start() -> None:
    """Started anyway, no replica would ever lead and nothing periodic would run."""
    with pytest.raises(LeaseUnreachableError, match="nats-self"):
        await LeaseLeadership(Unwritable(), "orchestrator-1", LEASE).start()
