"""Deciding when the cutover is safe.

Flipping the server to operator mode strands every agent that does not already
hold credentials, and a stranded agent cannot be reached to be given any. The
rollout's job is to say plainly whether anyone would be left behind.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership, AgentPk
from dooservice_orchestrator.modules.nats_identity.fleet import FleetCredentials
from dooservice_orchestrator.modules.nats_identity.identity import AgentIdentity


def agent(agent_id: str, *, online: bool = True, ownership: AgentOwnership = AgentOwnership.DEDICATED) -> Agent:
    return Agent(
        id=uuid.uuid4(),
        agent_id=agent_id,
        name=agent_id,
        ownership=ownership,
        owner_org_id=None,
        region="eu-west",
        server_ip="",
        last_seen=datetime.now(UTC) - (timedelta() if online else timedelta(hours=2)),
        registered_at=datetime.now(UTC),
        uptime_seconds=0,
        last_backup_at=None,
        last_backup_ok=None,
        cpu_percent=None,
        mem_percent=None,
        mem_used_gb=None,
        mem_total_gb=None,
        disk_used_gb=None,
        disk_total_gb=None,
    )


class FakeAgents:
    def __init__(self, agents: list[Agent]) -> None:
        self._agents = agents
        self.recorded: dict[AgentPk, datetime] = {}

    async def list_all(self) -> list[Agent]:
        return self._agents

    async def record_credentials(self, agent_pk: AgentPk, issued_at: datetime, public_key: str | None = None) -> None:
        self.recorded[agent_pk] = issued_at


class FakeCredentials:
    def __init__(self, refuse: set[str] | None = None) -> None:
        self.delivered: list[str] = []
        self.refuse = refuse or set()

    async def deliver_to_agent(self, agent: Agent) -> AgentIdentity:
        if agent.agent_id in self.refuse:
            raise TimeoutError("no reply")
        self.delivered.append(agent.agent_id)
        return AgentIdentity(expires_at=123)


def rollout_for(agents: list[Agent], credentials: FakeCredentials | None = None) -> FleetCredentials:
    return FleetCredentials(credentials or FakeCredentials(), FakeAgents(agents))


async def test_every_online_agent_is_handed_an_identity() -> None:
    credentials = FakeCredentials()

    rollout = await rollout_for([agent("a"), agent("b")], credentials).deliver_to_all()

    assert rollout.delivered == ["a", "b"]
    assert not rollout.offline
    assert not rollout.failed


async def test_an_offline_agent_blocks_the_cutover() -> None:
    """It cannot be pushed to now, and it will not come back after the switch."""
    rollout = await rollout_for([agent("a"), agent("sleeping", online=False)]).deliver_to_all()

    assert rollout.offline == ["sleeping"]


async def test_an_agent_that_does_not_answer_blocks_the_cutover() -> None:
    credentials = FakeCredentials(refuse={"mute"})

    rollout = await rollout_for([agent("a"), agent("mute")], credentials).deliver_to_all()

    assert "mute" in rollout.failed
    assert rollout.delivered == ["a"]


async def test_one_failure_does_not_stop_the_rest() -> None:
    credentials = FakeCredentials(refuse={"mute"})

    await rollout_for([agent("mute"), agent("a"), agent("b")], credentials).deliver_to_all()

    assert credentials.delivered == ["a", "b"]


async def test_only_identities_past_the_renewal_age_are_renewed() -> None:
    """A restart used to hand the whole fleet a new identity a minute after boot."""
    now = datetime.now(UTC)
    fresh, stale, unknown = agent("fresh"), agent("stale"), agent("unknown")
    fresh.nats_issued_at = now - timedelta(days=1)
    stale.nats_issued_at = now - timedelta(days=8)
    credentials = FakeCredentials()
    roster = FakeAgents([fresh, stale, unknown])

    await FleetCredentials(credentials, roster).deliver_due(now)

    assert sorted(credentials.delivered) == ["stale", "unknown"]
    assert set(roster.recorded) == {stale.id, unknown.id}
