"""`*.<server's domain>`, for a server with a domain of its own.

Under the platform's domain unknown names are answered centrally; under a server's own
domain the wildcard points at that server so its status page answers.
"""

from __future__ import annotations

import uuid

from .constants import WILDCARD_LABEL
from .domain import HostnameOwner
from .ports import PlatformDomainsPort


class ServerWildcard:
    def __init__(self, domains: PlatformDomainsPort) -> None:
        self.domains = domains

    async def keep(self, agent_id: str, agent_pk: uuid.UUID, target: str, suffix: str) -> None:
        if not suffix:
            await self.domains.retract(HostnameOwner.SERVER_WILDCARD, agent_id)
            return
        await self.domains.publish(
            WILDCARD_LABEL, target, HostnameOwner.SERVER_WILDCARD, agent_id, agent_pk=agent_pk, suffix=suffix
        )
