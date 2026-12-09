"""Who is asking, on a route an agent calls over HTTP.

A JWT travels in every NATS connection, so for an agent with its own key a copy is not
enough: the key must be the one on file and the request signed by its seed over method,
path, moment and body. An agent without its own key is believed on its JWT alone.
Replaced keys and keys of removed servers are refused.
"""

from __future__ import annotations

import time
from typing import Protocol

from dooservice_transport.constants import SIGNATURE_HEADER, SIGNED_AT_HEADER
from dooservice_transport.request_signature import RequestSignature
from fastapi import Request

from dooservice_orchestrator.modules.agents.domain import Agent

from .errors import CredentialNotRecognisedError
from .service import CredentialService
from .verifier import AgentClaims


class KnownAgents(Protocol):
    async def find_by_agent_id(self, agent_id: str) -> Agent | None: ...


class AgentRequests:
    def __init__(self, credentials: CredentialService, agents: KnownAgents) -> None:
        self.credentials = credentials
        self.agents = agents

    async def agent_of(self, request: Request, credential: str) -> Agent | None:
        """None for an agent with no row: removed, or never enrolled."""
        claims = self.credentials.current_claims(credential)
        agent = await self.agents.find_by_agent_id(claims.agent_id)
        if agent is None:
            return None
        await self.ensure_signed(request, claims, agent)
        return agent

    @staticmethod
    async def ensure_signed(request: Request, claims: AgentClaims, agent: Agent) -> None:
        signature = request.headers.get(SIGNATURE_HEADER, "")
        if agent.owns_nats_key:
            if claims.public_key != agent.nats_public_key:
                raise CredentialNotRecognisedError("it is not for the key this agent holds now")
            if not signature:
                raise CredentialNotRecognisedError("the request is not signed")
        if signature and not RequestSignature.verifies(
            claims.public_key,
            request.method,
            request.url.path,
            request.headers.get(SIGNED_AT_HEADER, ""),
            signature,
            await request.body(),
            int(time.time()),
        ):
            raise CredentialNotRecognisedError("the request's signature does not verify, or was not made now")
