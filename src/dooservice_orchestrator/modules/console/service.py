"""Every check on whether a console may open is made here, before the agent is asked; the
agent's own barrier on production is a second lock. One AI session per environment is the
agent's to enforce, since only it knows which are still running.
"""

from __future__ import annotations

import logging

from dooservice_kernel.errors import DomainError
from dooservice_transport.errors import AgentError
import msgspec
import nats.errors

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.nats_identity.api import CredentialService
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.ports import GitHubIntegrationPort
from dooservice_protocol import (
    OPERATOR_CAPABILITY_PREFIX,
    AgentCapability,
    ConsoleCloseArgs,
    ConsoleOpenArgs,
    ConsoleTool,
    EnvironmentState,
    JobKind,
    ListedEnvironment,
)

from .constants import PULL_REQUESTS_LISTED
from .domain import ConsolePullRequest, ConsoleSession, OpenedConsole, SessionId
from .errors import (
    ConsoleAgentUnreachableError,
    ConsoleEnvironmentNotFoundError,
    ConsoleEnvironmentStoppedError,
    ConsoleOperatorUnavailableError,
    ConsoleRefusedError,
    ConsoleSessionNotFoundError,
    ConsoleUnsupportedError,
)
from .production_gate import ProductionConsoleGate
from .repository import ConsolePullRequestRepository, ConsoleSessionRepository

log = logging.getLogger(__name__)


class EndReason:
    REFUSED = "refused"
    UNREACHABLE = "unreachable"
    CLOSED = "closed"


class ConsoleService:
    def __init__(
        self,
        transport: JobTransport,
        credentials: CredentialService,
        sessions: ConsoleSessionRepository,
        agents: AgentRepository,
        github: GitHubIntegrationPort | None = None,
    ) -> None:
        self.transport = transport
        self.credentials = credentials
        self.sessions = sessions
        self.agents = agents
        self.github = github
        self.gate = ProductionConsoleGate()
        self.pull_requests = ConsolePullRequestRepository()

    @staticmethod
    async def author(access: ProjectAccess) -> tuple[str, str]:
        user = await UserRepository().get(access.user_id)
        return user.display_name or user.email, user.email

    async def publishing_token(self, access: ProjectAccess) -> str:
        """What `dooservice publish` pushes with; empty for whoever may not publish."""
        if self.github is None or Permission.CODE_PUBLISH not in access.membership.permissions:
            return ""
        return await self.github.sealed_token(access.project_id, access.agent_pk)

    async def open(
        self,
        access: ProjectAccess,
        environment_id: str,
        tool: ConsoleTool,
        cols: int,
        rows: int,
        language: str = "",
    ) -> OpenedConsole:
        agent = await self.agents.get(access.agent_pk)
        if not agent.can(AgentCapability.CONSOLE):
            raise ConsoleUnsupportedError(access.agent_id)
        environment = await self.environment(access, environment_id)
        production = environment.production
        policy = await self.gate.admit(access, tool, agent) if production else None
        if environment.runtime_state is not EnvironmentState.RUNNING:
            raise ConsoleEnvironmentStoppedError(environment_id)
        odoo_version = environment.odoo_version
        if not agent.can(f"{OPERATOR_CAPABILITY_PREFIX}{odoo_version}"):
            raise ConsoleOperatorUnavailableError(odoo_version)

        session = await self.sessions.create(
            org_id=access.mapping.org_id,
            project_id=access.project_id,
            environment_id=environment_id,
            agent_pk=access.agent_pk,
            agent_id=access.agent_id,
            user_id=access.user_id,
            tool=str(tool),
            production=production,
        )
        author_name, author_email = await self.author(access)
        args = ConsoleOpenArgs(
            session_id=str(session.id),
            environment_id=environment_id,
            tool=tool,
            cols=cols,
            rows=rows,
            language=language,
            author_name=author_name,
            author_email=author_email,
            sealed_token="" if production else await self.publishing_token(access),
            user_id=str(access.user_id),
            production=production,
            production_ai=bool(policy and policy.production_ai),
        )
        try:
            await self.transport.request_agent(access.agent_id, str(JobKind.CONSOLE_OPEN), msgspec.to_builtins(args))
        except AgentError as error:
            await self.sessions.end(session.id, EndReason.REFUSED)
            await self.sessions.note_error(session.id, str(error))
            raise ConsoleRefusedError(str(error)) from error
        except (nats.errors.NoRespondersError, TimeoutError) as error:
            await self.sessions.end(session.id, EndReason.UNREACHABLE)
            raise ConsoleAgentUnreachableError(access.agent_id) from error

        log.info("console %s opened by %s on %s", session.id, access.user_id, environment_id)
        return self.handed_over(session)

    async def renew(self, access: ProjectAccess, session_id: SessionId) -> OpenedConsole:
        """Also how a reloaded page reconnects. A production session passes the gate again,
        so a revoked role or policy ends it at the next renewal."""
        session = await self.held(access, session_id)
        if session.production:
            try:
                await self.gate.admit(access, ConsoleTool(session.tool), await self.agents.get(access.agent_pk))
            except DomainError:
                await self.close(access, session_id)
                raise
        return self.handed_over(session)

    async def close(self, access: ProjectAccess, session_id: SessionId) -> None:
        """An agent that does not answer cannot report the exit either, so the row is closed here."""
        session = await self.held(access, session_id)
        args = ConsoleCloseArgs(session_id=str(session.id), reason=EndReason.CLOSED)
        try:
            await self.transport.request_agent(session.agent_id, str(JobKind.CONSOLE_CLOSE), msgspec.to_builtins(args))
        except (AgentError, nats.errors.NoRespondersError, TimeoutError):
            log.warning("console %s: its server did not confirm the close", session.id)
            await self.sessions.end(session.id, EndReason.UNREACHABLE)

    async def recent(self, access: ProjectAccess, environment_id: str, limit: int = 20) -> list[ConsoleSession]:
        return await self.sessions.list_for_environment(access.project_id, environment_id, limit)

    async def published(self, access: ProjectAccess, environment_id: str) -> list[ConsolePullRequest]:
        return await self.pull_requests.list_for_environment(access.project_id, environment_id, PULL_REQUESTS_LISTED)

    async def held(self, access: ProjectAccess, session_id: SessionId) -> ConsoleSession:
        session = await self.sessions.get(session_id)
        if session.project_id != access.project_id or not session.held_by(access.user_id):
            raise ConsoleSessionNotFoundError(str(session_id))
        return session

    async def environment(self, access: ProjectAccess, environment_id: str) -> ListedEnvironment:
        try:
            reply = await AgentQueries(self.transport).environments(
                access.agent_id, access.mapping.project_name, access.project_id
            )
        except (nats.errors.NoRespondersError, TimeoutError) as error:
            raise ConsoleAgentUnreachableError(access.agent_id) from error
        found = reply.find(environment_id)
        if found is None:
            raise ConsoleEnvironmentNotFoundError(environment_id)
        return found

    def handed_over(self, session: ConsoleSession) -> OpenedConsole:
        credentials = self.credentials.for_console(session.agent_id, str(session.id))
        return OpenedConsole(
            session_id=session.id,
            agent_id=session.agent_id,
            nats_ws_url=self.transport.websocket_url(),
            nats_creds=credentials.to_creds_file(),
            expires_at=credentials.expires_at,
        )
