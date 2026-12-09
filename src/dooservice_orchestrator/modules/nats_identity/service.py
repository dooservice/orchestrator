"""Hands out NATS identities: long-lived ones for agents, delivered over the bus they are
already connected to, and short ones for browsers. An agent that keeps its own key gets
only the JWT; the seed never travels."""

from __future__ import annotations

import base64
import binascii
import logging
import time
from typing import Any

from dooservice_transport.subjects import Subjects
from dooservice_transport.user_key import UserPublicKey
import nkeys

from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_protocol import JobKind

from . import profiles
from .config import NatsConfig
from .constants import (
    AGENT_TTL_SECONDS,
    BROWSER_TTL_SECONDS,
    CONSOLE_TTL_SECONDS,
    DELIVERY_TIMEOUT_SECONDS,
    NOTICES_TTL_SECONDS,
    POSSESSION_WINDOW_SECONDS,
    RENEWAL_GRACE_SECONDS,
)
from .errors import AgentNotEntitledError, CredentialNotRecognisedError
from .identity import AgentIdentity
from .minter import CredentialMinter, Credentials
from .verifier import AgentClaims, CredentialVerifier

log = logging.getLogger(__name__)


class CredentialService:
    def __init__(self, config: NatsConfig, transport: JobTransport) -> None:
        self.config = config
        self.transport = transport
        self._minter = CredentialMinter(config.account_signing_key, config.account_public_key)
        self._verifier = CredentialVerifier(config.account_signing_key)

    def for_browser(self, job_id: str) -> str:
        return self._minter.issue(
            f"ui-{job_id}", profiles.NatsProfiles.browser(job_id), BROWSER_TTL_SECONDS
        ).to_creds_file()

    def for_notices(self, user_id: str, org_ids: list[str]) -> Credentials:
        """Asked for again by the panel before it lapses, so a membership ended reaches it soon."""
        return self._minter.issue(f"notices-{user_id}", profiles.NatsProfiles.notices(org_ids), NOTICES_TTL_SECONDS)

    def for_console(self, agent_id: str, session_id: str) -> Credentials:
        """Short-lived on purpose and asked for again while the session lives: a stolen one
        gives a terminal for minutes."""
        return self._minter.issue(
            f"console-{session_id}",
            profiles.NatsProfiles.console(agent_id, session_id),
            CONSOLE_TTL_SECONDS,
        )

    def for_agent(self, agent_id: str) -> Credentials:
        return self._minter.issue(
            f"agent-{agent_id}", profiles.NatsProfiles.agent(agent_id, own_key=False), AGENT_TTL_SECONDS
        )

    def identity_for(self, agent_id: str, public_key: str) -> AgentIdentity:
        """Only an agent with its own key gets the narrow job-queue grants: it creates the
        queue by name, which an agent without a key does not know to do."""
        if public_key:
            jwt, expires_at = self._minter.issue_for_key(
                f"agent-{agent_id}", public_key, profiles.NatsProfiles.agent(agent_id), AGENT_TTL_SECONDS
            )
            return AgentIdentity(expires_at=expires_at, jwt=jwt, nats_url=self.config.agent_url)
        issued = self.for_agent(agent_id)
        return AgentIdentity(expires_at=issued.expires_at, creds=issued.to_creds_file(), nats_url=self.config.agent_url)

    async def deliver_to_agent(self, agent: Agent) -> AgentIdentity:
        """Request-reply on purpose: an identity the agent did not confirm storing does not count."""
        identity = self.identity_for(agent.agent_id, agent.nats_public_key)
        await self.transport.request_agent(
            agent.agent_id,
            str(JobKind.NATS_CREDENTIALS_SET),
            identity.delivery(),
            timeout=DELIVERY_TIMEOUT_SECONDS,
        )
        log.info(
            "Delivered NATS credentials to %s (inbox %s, %s, expires %d)",
            agent.agent_id,
            Subjects.agent_inbox_prefix(agent.agent_id),
            "its own key" if identity.jwt else "a key made here",
            identity.expires_at,
        )
        return identity

    def for_key(self, name: str, public_key: str, permissions: dict[str, Any]) -> tuple[str, int]:
        """A credential for a key another module vouches for, with the permissions it sets."""
        return self._minter.issue_for_key(f"agent-{name}", public_key, permissions, AGENT_TTL_SECONDS)

    @staticmethod
    def signed_by(public_key: str, nonce: str, signature: str) -> bool:
        """Proof of holding the key's seed: a signed moment close to now."""
        if not nonce.isdigit() or abs(time.time() - int(nonce)) > POSSESSION_WINDOW_SECONDS:
            return False
        try:
            key = UserPublicKey(public_key)
            signature_bytes = base64.urlsafe_b64decode(signature)
        except (nkeys.ErrInvalidPublicKey, binascii.Error):
            return False
        return key.signed(nonce.encode(), signature_bytes)

    def agent_id_of(self, document: str) -> str:
        return self._verifier.agent_id_of(document)

    def current_claims(self, document: str) -> AgentClaims:
        return self._verifier.current_claims(document)

    def lapsed_claims(self, document: str) -> AgentClaims:
        """For a renewal: an expired one is accepted within the grace period."""
        return self._verifier.current_claims(document, RENEWAL_GRACE_SECONDS)

    @staticmethod
    def ensure_possession(claims: AgentClaims, nonce: str, signature: str) -> None:
        if not CredentialService.signed_by(claims.public_key, nonce, signature):
            raise CredentialNotRecognisedError("the renewal is not signed now by this credential's seed")

    @staticmethod
    def ensure_entitled(claims: AgentClaims, agent: Agent | None) -> Agent:
        """A deleted or unclaimed agent gets no new identity: running out is how access is withdrawn."""
        if agent is None or agent.agent_id != claims.agent_id or agent.ownership is not AgentOwnership.DEDICATED:
            raise AgentNotEntitledError(claims.agent_id)
        return agent
