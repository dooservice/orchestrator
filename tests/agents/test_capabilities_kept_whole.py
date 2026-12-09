"""A server that announces more than the old column holds is still heard, with every capability.

The old column takes 255 characters; a heartbeat longer than that used to be refused,
and its server read as offline.
"""

from __future__ import annotations

from dooservice_transport.protocol.messages import AgentHeartbeat

from dooservice_orchestrator.modules.agents.fleet.heartbeat import AnnouncedCapabilities
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository

MANY = [f"operator/{version}.0" for version in range(16, 40)] + ["brain/build", "assistant/config"]


def test_the_old_column_keeps_only_whole_names_that_fit() -> None:
    fitting = AnnouncedCapabilities.fitting(MANY)

    assert len(fitting) <= 255
    assert set(fitting.split()) <= set(MANY)


async def test_every_capability_is_read_back_from_the_new_column(factory) -> None:
    agent = await factory.agent()
    telemetry = {"capabilities": AnnouncedCapabilities.fitting(MANY), "announced_capabilities": " ".join(MANY)}

    await AgentModel.filter(id=agent.id).update(**telemetry)

    stored = await AgentRepository().get(agent.id)
    assert set(stored.capabilities) == set(MANY)
    assert AgentHeartbeat(agent_id="a", region="eu", capabilities=MANY).capabilities == MANY
