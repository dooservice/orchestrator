"""The orchestrator pushes new identities long before they expire, because an agent whose
credentials lapsed can no longer reach NATS to ask for one.

The issue time is kept on the agent's row, so a restart renews nobody who does not need it.
Expiry is how access is withdrawn: revoking an organization lets its agents' credentials run out.
"""

from __future__ import annotations

from datetime import UTC, datetime
import logging

from dooservice_kernel.periodic import Periodic

from .constants import FIRST_PASS_DELAY_SECONDS, RENEWAL_CHECK_EVERY_SECONDS
from .fleet import FleetCredentials
from .ports import AgentRecords
from .service import CredentialService

log = logging.getLogger(__name__)


class CredentialRenewal(Periodic):
    def __init__(self, credentials: CredentialService, agents: AgentRecords) -> None:
        self.fleet = FleetCredentials(credentials, agents)
        super().__init__(
            "credential renewal",
            self.renew,
            every=RENEWAL_CHECK_EVERY_SECONDS,
            first_after=FIRST_PASS_DELAY_SECONDS,
            jitter=0,
        )

    async def renew(self) -> None:
        rollout = await self.fleet.deliver_due(datetime.now(UTC))
        if rollout.offline or rollout.failed:
            log.warning(
                "credential renewal incomplete: %s — these agents lose access when their current identity expires",
                rollout.summary(),
            )
