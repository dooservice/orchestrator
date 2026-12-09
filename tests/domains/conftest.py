"""A DNS provider that records instead of calling one."""

from __future__ import annotations

from dooservice_transport.protocol.messages import AgentHeartbeat
import msgspec

from dooservice_orchestrator.testing.fakes import FakeMessage


class FakeDnsManager:
    """Stands in for `CloudflareDnsManager`. What the tests assert on is the calls it
    received: whether a record was written at all is the whole question in most of
    them, and a count of one versus a count of every heartbeat is the difference
    between a working design and a rate limit."""

    def __init__(self) -> None:
        self.written: list[tuple[str, str]] = []
        self.removed: list[str] = []
        self.fail_removals = False

    async def ensure_record(self, fqdn: str, target: str) -> None:
        self.written.append((fqdn, target))

    async def remove_record(self, fqdn: str) -> None:
        if self.fail_removals:
            raise RuntimeError("the DNS provider is unreachable")
        self.removed.append(fqdn)

    async def add_text_record(self, fqdn: str, value: str) -> None:
        self.written.append((fqdn, value))

    async def remove_text_record(self, fqdn: str, value: str) -> None:
        self.removed.append(fqdn)

    async def close(self) -> None:
        return None


def heartbeat_from(agent_id: str, server_ip: str) -> FakeMessage:
    """A heartbeat on the agent's own subject; it counts only for an enrolled agent."""
    beat = AgentHeartbeat(agent_id=agent_id, region="eu", server_ip=server_ip)
    return FakeMessage(f"agents.{agent_id}.heartbeat", msgspec.json.encode(beat))
