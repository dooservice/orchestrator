"""Daily renewal; an offline server is simply retried the next day."""

from __future__ import annotations

import logging

from dooservice_kernel.periodic import Periodic

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository

from .constants import RENEWAL_SWEEP_INTERVAL_SECONDS
from .names import CertifiedNames
from .service import CertificateService

log = logging.getLogger(__name__)


class CertificateSweeper(Periodic):
    def __init__(
        self,
        certificates: CertificateService,
        agents: AgentRepository,
        hostnames: PublishedHostnameRepository,
    ) -> None:
        self.certificates = certificates
        self.agents = agents
        self.hostnames = hostnames
        super().__init__(
            "certificate renewal",
            self.sweep,
            every=RENEWAL_SWEEP_INTERVAL_SECONDS,
            first_after=RENEWAL_SWEEP_INTERVAL_SECONDS,
            jitter=0,
        )

    async def sweep(self) -> int:
        renewed = 0
        for agent in await self.agents.list_all():
            domains = await CertifiedNames(self.hostnames).of(agent)
            if not domains:
                continue
            try:
                before = await self.certificates.certificates.find(agent.id)
                after = await self.certificates.ensure_for(agent, domains)
                renewed += int(after is not None and (before is None or after.issued_at != before.issued_at))
            except Exception:
                log.warning("could not renew the certificate of %s", agent.agent_id, exc_info=True)
        return renewed
