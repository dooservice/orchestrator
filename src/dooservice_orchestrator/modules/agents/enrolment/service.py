from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import uuid

import msgspec
from spica.database.unit_of_work import UnitOfWork
from spica.security.tokens import TokenGenerator

from dooservice_orchestrator.modules.orgs.api import OrgService
from dooservice_orchestrator.modules.orgs.domain import OrgRole

from ..constants import ENROLLMENT_TOKEN_TTL_SECONDS, RETIRED_ID_HELD, STALE_AFTER
from ..domain import Agent, AgentOwnership, AgentPk, EnrollmentToken, ServerNetwork
from ..errors import (
    AgentAlreadyOwnedError,
    AgentIdRetiredError,
    AgentNotFoundError,
    EnrollmentTokenInvalidError,
)
from ..ports import AgentAccessPort, NullServerDomainPort, ServerDomainPort
from ..repository import AgentRepository, EnrollmentTokenRepository


class IssuedToken:
    """The plaintext exists only in this response; only its hash is stored."""

    def __init__(self, record: EnrollmentToken, plaintext: str) -> None:
        self.record = record
        self.plaintext = plaintext


class EnrollmentService:
    """The agent proves its organization with a one-time token; a heartbeat's claims
    are never trusted for ownership."""

    def __init__(
        self,
        agents: AgentRepository,
        tokens: EnrollmentTokenRepository,
        generator: TokenGenerator,
        domains: ServerDomainPort | None = None,
    ) -> None:
        self.agents = agents
        self.tokens = tokens
        self.generator = generator
        self.domains = domains or NullServerDomainPort()

    def hash_token(self, plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode()).hexdigest()

    async def issue(self, org_id: uuid.UUID, created_by: uuid.UUID, label: str, timezone: str = "") -> IssuedToken:
        """`timezone` is the creator's; the enrolled server starts with it."""
        plaintext = self.generator.generate()
        expires_at = datetime.now(UTC) + timedelta(seconds=ENROLLMENT_TOKEN_TTL_SECONDS)
        record = await self.tokens.create(
            org_id=org_id,
            token_hash=self.hash_token(plaintext),
            label=label,
            created_by=created_by,
            expires_at=expires_at,
            timezone=timezone,
        )
        return IssuedToken(record, plaintext)

    async def enroll(
        self,
        plaintext: str,
        agent_id: str,
        private: bool = False,
    ) -> Agent:
        """Called by the agent with no session: the token is the credential.

        `private` is trusted here only, since the installer knows the machine's network.
        The domain is never the agent's to choose: a private server gets one named after
        it, because the shared zone would publish an address only its network can reach.
        """
        record = await self.tokens.find_by_hash(self.hash_token(plaintext))
        if record is None or record.is_spent(datetime.now(UTC)):
            raise EnrollmentTokenInvalidError()
        await self.ensure_not_retired(agent_id)
        agent = await self.agents.ensure_registered(agent_id)
        if agent.ownership is not AgentOwnership.UNCLAIMED and agent.owner_org_id != record.org_id:
            raise AgentAlreadyOwnedError(agent_id)
        async with UnitOfWork.atomic():
            enrolled = await self.agents.set_ownership(agent.id, AgentOwnership.DEDICATED, record.org_id)
            if private:
                domain = enrolled.local_domain or self.domains.domain_for_server(
                    agent_id, await self.agents.domains_in_use()
                )
                enrolled = await self.agents.set_network(agent.id, str(ServerNetwork.PRIVATE), domain)
            if record.timezone and not enrolled.update_schedule.timezone:
                schedule = msgspec.structs.replace(enrolled.update_schedule, timezone=record.timezone)
                enrolled = await self.agents.set_update_schedule(agent.id, schedule)
            if not await self.tokens.claim(record.id, agent.id):
                raise EnrollmentTokenInvalidError()
        return enrolled

    async def ensure_not_retired(self, agent_id: str) -> None:
        """NATS cannot revoke an identity before it expires, so a removed server's id is
        held until then, or old credentials would receive the new server's jobs. A server
        whose row still exists is being reinstalled and keeps its id."""
        if await self.agents.find_by_agent_id(agent_id) is not None:
            return
        retired_at = await self.agents.retired_since(agent_id)
        if retired_at is not None and datetime.now(UTC) - retired_at < RETIRED_ID_HELD:
            raise AgentIdRetiredError(agent_id, (retired_at + RETIRED_ID_HELD).date().isoformat())


class AgentDirectory:
    def __init__(
        self,
        agents: AgentRepository,
        orgs: OrgService,
        access: AgentAccessPort,
    ) -> None:
        self.agents = agents
        self.orgs = orgs
        self.access = access

    async def list_for_org(self, org_id: uuid.UUID) -> list[Agent]:
        """By ownership, never through a shared project: that would expose another
        organization's hostname, telemetry and disk."""
        return self._sorted(await self.agents.list_dedicated_for_org(org_id))

    @staticmethod
    def _sorted(agents: list[Agent]) -> list[Agent]:
        return sorted(agents, key=lambda agent: (agent.region, agent.name))

    async def find_for_org(self, agent_pk: AgentPk, org_id: uuid.UUID) -> Agent:
        """One of the organization's own servers; any other is not found, the same as one that does not exist."""
        agent = await self.agents.get(agent_pk)
        if agent.ownership is not AgentOwnership.DEDICATED or agent.owner_org_id != org_id:
            raise AgentNotFoundError(str(agent_pk))
        return agent

    async def placement_options(self, org_id: uuid.UUID) -> list[Agent]:
        return self._sorted(await self.agents.list_dedicated_for_org(org_id))

    async def authorize_settings(self, agent_pk: AgentPk, user_id: uuid.UUID) -> Agent:
        agent = await self.agents.get(agent_pk)
        if agent.ownership is not AgentOwnership.DEDICATED or agent.owner_org_id is None:
            raise AgentNotFoundError(str(agent_pk))
        await self.orgs.resolve(agent.owner_org_id, user_id, OrgRole.ADMIN)
        return agent

    async def authorize_delete(self, agent_pk: AgentPk, user_id: uuid.UUID) -> Agent:
        """Every project on the server must also allow the removal. Unclaimed agents are
        retired by `StaleEnrollmentSweeper`, not by anyone."""
        agent = await self.agents.get(agent_pk)
        if agent.ownership is not AgentOwnership.DEDICATED or agent.owner_org_id is None:
            raise AgentNotFoundError(str(agent_pk))
        await self.orgs.resolve(agent.owner_org_id, user_id, OrgRole.ADMIN)
        await self.access.authorize_agent_delete(agent_pk, user_id)
        return agent

    @staticmethod
    def gone_quiet(agent: Agent) -> bool:
        """Measured from registration when there was never a heartbeat."""
        since = agent.last_seen or agent.registered_at
        if since is None:
            return True
        return datetime.now(UTC) - since > STALE_AFTER
