"""Handing one agent the domain it serves.

Request-reply rather than fire-and-forget, so a change that never reached the proxy is
not reported as done.
"""

from __future__ import annotations

import logging

from dooservice_models import TlsMode
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import JobKind, ProxyConfigureArgs

from .config import PlatformDomainConfig
from .constants import DELIVERY_TIMEOUT_SECONDS

log = logging.getLogger(__name__)


class ProxyConfigDelivery:
    def __init__(self, config: PlatformDomainConfig, transport: JobTransport) -> None:
        self.config = config
        self.transport = transport

    def args_for(self, agent: Agent) -> ProxyConfigureArgs:
        """Every field is public; see `ProxyConfigureArgs`."""
        return ProxyConfigureArgs(
            base_domain=agent.domain_suffix or self.config.base_domain,
            secondary_domains=self.config.secondary_domains,
            acme_email=self.config.acme_email,
            staging=self.config.acme_staging,
            dashboard_enabled=self.config.dashboard_enabled,
            dashboard_domain=self.config.dashboard_domain,
            server_ip=agent.server_ip,
            tls_mode=TlsMode.SUPPLIED if agent.private else TlsMode.ACME_HTTP,
        )

    def payload_for(self, agent: Agent) -> dict:
        args = self.args_for(agent)
        return {
            "base_domain": args.base_domain,
            "secondary_domains": args.secondary_domains,
            "acme_email": args.acme_email,
            "staging": args.staging,
            "dashboard_enabled": args.dashboard_enabled,
            "dashboard_domain": args.dashboard_domain,
            "server_ip": args.server_ip,
            "tls_mode": args.tls_mode,
        }

    async def deliver_to_agent(self, agent: Agent) -> dict:
        payload = self.payload_for(agent)
        result = await self.transport.request_agent(
            agent.agent_id,
            str(JobKind.PROXY_CONFIGURE),
            payload,
            timeout=DELIVERY_TIMEOUT_SECONDS,
        )
        log.info("Delivered proxy config to %s (base_domain %s)", agent.agent_id, payload["base_domain"])
        return result
