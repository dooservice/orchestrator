"""Renewal over HTTP, for an agent whose credentials already lapsed and so cannot use NATS,
and for one moving to a key of its own.

No session: the credential says who is asking, a moment signed with its seed proves
possession, and an agent with its own key also signs the request.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .agent_requests import AgentRequests
from .credential_field import AgentCredential, NatsUserKey
from .dependencies import AgentRecordsDep, CredentialServiceDep
from .errors import CredentialNotRecognisedError


class RenewCredentialsRequest(BaseModel):
    """`public_key` is sent by an agent that keeps its own key: the new JWT is issued for it."""

    credential: AgentCredential
    nonce: str = Field(default="", max_length=32)
    signature: str = Field(default="", max_length=256)
    public_key: NatsUserKey = ""


class RenewedCredentials(BaseModel):
    creds: str = ""
    jwt: str = ""
    expires_at: int = 0
    nats_url: str = ""


class AgentCredentialsController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/agents", tags=["agents"])
        self.router.add_api_route(
            "/credentials/renew",
            self.renew,
            methods=["POST"],
            response_model=RenewedCredentials,
        )

    async def renew(
        self,
        data: RenewCredentialsRequest,
        request: Request,
        credentials: CredentialServiceDep,
        agents: AgentRecordsDep,
    ) -> RenewedCredentials:
        claims = credentials.lapsed_claims(data.credential)
        agent = credentials.ensure_entitled(claims, await agents.find_by_agent_id(claims.agent_id))
        credentials.ensure_possession(claims, data.nonce, data.signature)
        await AgentRequests.ensure_signed(request, claims, agent)
        if agent.owns_nats_key and not data.public_key:
            raise CredentialNotRecognisedError("this agent keeps its own key, and a renewal has to name it")
        identity = credentials.identity_for(agent.agent_id, data.public_key)
        await agents.record_credentials(agent.id, datetime.now(UTC), data.public_key or None)
        return RenewedCredentials(
            creds=identity.creds, jwt=identity.jwt, expires_at=identity.expires_at, nats_url=identity.nats_url
        )
