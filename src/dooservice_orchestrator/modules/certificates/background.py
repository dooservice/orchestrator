from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository

from .domain import AgentCertificate

log = logging.getLogger(__name__)


class CertificateIssuer(Protocol):
    async def ensure_for(self, agent: Agent, domains: list[str]) -> AgentCertificate | None: ...


class BackgroundIssuing:
    """Issues a private server's certificate in the background, since ACME takes too long to wait on.

    The proxy picks the certificate up when it lands.
    """

    def __init__(self, certificates: CertificateIssuer | None) -> None:
        self.certificates = certificates
        self.running: set[asyncio.Task[None]] = set()

    def start(self, agent: Agent) -> None:
        if self.certificates is None:
            return
        task = asyncio.create_task(self.issue(self.certificates, agent))
        self.running.add(task)
        task.add_done_callback(self.running.discard)

    @staticmethod
    async def issue(certificates: CertificateIssuer, agent: Agent) -> None:
        try:
            domains = await PublishedHostnameRepository.fqdns_for_agent(agent.id)
            await certificates.ensure_for(agent, domains)
        except Exception:
            log.warning("could not issue the certificate of %s", agent.agent_id, exc_info=True)
