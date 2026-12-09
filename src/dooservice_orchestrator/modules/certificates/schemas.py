from __future__ import annotations

from datetime import datetime

from dooservice_kernel.http import Schema

from dooservice_orchestrator.modules.agents.domain import Agent

from .domain import AgentCertificate


class CertificateResponse(Schema):
    private: bool
    local_domain: str
    domains: list[str]
    covered: list[str]
    issued_at: datetime | None
    expires_at: datetime | None

    @classmethod
    def of(cls, agent: Agent, certificate: AgentCertificate | None, expected: list[str]) -> CertificateResponse:
        return cls(
            private=agent.private,
            local_domain=agent.local_domain,
            domains=expected,
            covered=certificate.domains if certificate else [],
            issued_at=certificate.issued_at if certificate else None,
            expires_at=certificate.expires_at if certificate else None,
        )
