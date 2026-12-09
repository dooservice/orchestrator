"""Certificates for servers the internet cannot reach.

The server makes its own key and returns a CSR, the name is proved here over DNS, and only the
signed certificate travels back: no customer secret crosses the bus and nothing is opened to the internet.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import uuid

from dooservice_transport.errors import AgentError
import httpx
import nats.errors

from dooservice_dns import DnsManager
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import JobKind

from .acme import AccountKey, AcmeClient
from .constants import (
    CSR_TIMEOUT_SECONDS,
    DELIVERY_TIMEOUT_SECONDS,
    LETS_ENCRYPT,
    LETS_ENCRYPT_STAGING,
    ORDER_TIMEOUT_SECONDS,
    RENEW_WITH_DAYS_LEFT,
)
from .domain import AgentCertificate
from .errors import AcmeFailedError, NoDnsProviderError, ServerNotPrivateError
from .models import CertificateExpiry
from .repository import AcmeAccountRepository, AgentCertificateRepository

log = logging.getLogger(__name__)


class CertificateService:
    def __init__(
        self,
        transport: JobTransport,
        accounts: AcmeAccountRepository,
        certificates: AgentCertificateRepository,
        dns: DnsManager | None,
        email: str,
        staging: bool = False,
        client_factory=None,
        sleep=None,
    ) -> None:
        self.transport = transport
        self.accounts = accounts
        self.certificates = certificates
        self.dns = dns
        self.email = email
        self.directory_url = LETS_ENCRYPT_STAGING if staging else LETS_ENCRYPT
        self.sleep = sleep
        self.client_factory = client_factory or (
            lambda: httpx.AsyncClient(timeout=ORDER_TIMEOUT_SECONDS, follow_redirects=True)
        )

    async def ensure_for(self, agent: Agent, domains: list[str]) -> AgentCertificate | None:
        wanted = sorted({domain.strip().lower() for domain in domains if domain.strip()})
        if not wanted:
            return None
        current = await self.certificates.find(agent.id)
        if current is not None and current.domains == wanted and not self.running_out(current):
            return current
        return await self.issue(agent, wanted)

    @staticmethod
    def running_out(certificate: AgentCertificate) -> bool:
        if certificate.expires_at is None:
            return True
        return certificate.expires_at - datetime.now(UTC) < timedelta(days=RENEW_WITH_DAYS_LEFT)

    async def issue(self, agent: Agent, domains: list[str]) -> AgentCertificate:
        if not agent.private:
            raise ServerNotPrivateError(agent.agent_id)
        if self.dns is None:
            raise NoDnsProviderError
        csr = await self.ask_for_signing_request(agent, domains)
        certificate = await self.sign(domains, csr, self.dns)
        await self.deliver(agent, domains, certificate)
        stored = await self.certificates.record(
            agent.id, domains, certificate, CertificateExpiry.expiry_of(certificate)
        )
        log.info("Certificate for %s covers %s until %s", agent.agent_id, ", ".join(domains), stored.expires_at)
        return stored

    async def ask_for_signing_request(self, agent: Agent, domains: list[str]) -> str:
        try:
            reply = await self.transport.request_agent(
                agent.agent_id,
                str(JobKind.PROXY_CERTIFICATE_REQUEST),
                {"domains": domains},
                timeout=CSR_TIMEOUT_SECONDS,
            )
        except (AgentError, nats.errors.NoRespondersError, TimeoutError) as error:
            raise AcmeFailedError(f"{agent.agent_id} did not produce a signing request: {error}") from error
        csr = str(reply.get("csr", ""))
        if "CERTIFICATE REQUEST" not in csr:
            raise AcmeFailedError(f"{agent.agent_id} sent no signing request")
        return csr

    async def sign(self, domains: list[str], csr: str, dns: DnsManager) -> str:
        pem, _ = await self.accounts.key_for(self.directory_url, self.email, AccountKey.create)
        async with self.client_factory() as client:
            acme = AcmeClient(AccountKey(pem), self.email, client, self.directory_url, self.sleep)
            certificate = await acme.order(domains, csr, dns)
            await self.accounts.remember_account(self.directory_url, acme.account)
        return certificate

    async def deliver(self, agent: Agent, domains: list[str], certificate: str) -> None:
        expires = CertificateExpiry.expiry_of(certificate)
        try:
            await self.transport.request_agent(
                agent.agent_id,
                str(JobKind.PROXY_CERTIFICATE),
                {
                    "domains": domains,
                    "certificate": certificate,
                    "expires_at": expires.isoformat() if expires else "",
                },
                timeout=DELIVERY_TIMEOUT_SECONDS,
            )
        except (AgentError, nats.errors.NoRespondersError, TimeoutError) as error:
            raise AcmeFailedError(f"{agent.agent_id} did not take the certificate: {error}") from error

    async def forget(self, agent_pk: uuid.UUID) -> None:
        certificate = await self.certificates.find(agent_pk)
        if certificate is not None:
            await self.certificates.record(agent_pk, [], "", None)
