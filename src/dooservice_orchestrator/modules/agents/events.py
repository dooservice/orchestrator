"""Events about servers. Any module may import this file: it imports nothing of the platform."""

from __future__ import annotations

import uuid

import msgspec


class AgentDeleted(msgspec.Struct, frozen=True):
    """Modules drop whatever they keep of the server, so a machine claimed again starts clean."""

    agent_pk: uuid.UUID
    agent_id: str


class AgentChanged(msgspec.Struct, frozen=True):
    """A server came back, or reports another version; a routine heartbeat is not a change."""

    agent_pk: uuid.UUID
    org_id: uuid.UUID | None
    online: bool
    version: str
