"""The agent queries whose answers this orchestrator reads, decoded into the protocol's replies.

Every caller gets the same typed shape whichever agent of the fleet answered: the replies
ignore what a newer agent adds and default what an older one leaves out. An answer that
still does not decode is the agent's fault and is raised as an `AgentError`, which every
list already treats as a server that did not answer.
"""

from __future__ import annotations

import uuid

from dooservice_transport.errors import AgentError
import msgspec

from dooservice_protocol import (
    BackupsReply,
    DeploymentsReply,
    DomainRemoveReply,
    DomainSetReply,
    DomainVerifyReply,
    EnvironmentsReply,
    LogsReply,
    OdooQueryArgs,
    OdooReply,
    WorkspaceArgs,
    WorkspaceReply,
)
from dooservice_protocol.jobs import JobKind

from .constants import AGENT_QUERY_TIMEOUT_SECONDS, ODOO_QUERY_TIMEOUT_SECONDS
from .ports import JobTransport


class AgentQueries:
    def __init__(self, transport: JobTransport) -> None:
        self.transport = transport

    async def ask[Reply](
        self, agent_id: str, kind: JobKind, args: dict, reply: type[Reply], timeout: int = AGENT_QUERY_TIMEOUT_SECONDS
    ) -> Reply:
        answered = await self.transport.request_agent(agent_id, str(kind), args, timeout=timeout)
        try:
            return msgspec.convert(answered, reply)
        except msgspec.ValidationError as unreadable:
            raise AgentError(f"{agent_id} answered {kind} with what cannot be read: {unreadable}") from unreadable

    async def environments(
        self,
        agent_id: str,
        project_name: str,
        project_id: uuid.UUID | None = None,
        timeout: int = AGENT_QUERY_TIMEOUT_SECONDS,
    ) -> EnvironmentsReply:
        args = {"project_name": project_name}
        if project_id is not None:
            args["project_id"] = str(project_id)
        return await self.ask(agent_id, JobKind.QUERY_ENVIRONMENTS, args, EnvironmentsReply, timeout)

    async def backups(
        self, agent_id: str, environment_id: str, timeout: int = AGENT_QUERY_TIMEOUT_SECONDS
    ) -> BackupsReply:
        return await self.ask(
            agent_id, JobKind.QUERY_BACKUPS, {"environment_id": environment_id}, BackupsReply, timeout
        )

    async def deployments(
        self, agent_id: str, environment_id: str, timeout: int = AGENT_QUERY_TIMEOUT_SECONDS
    ) -> DeploymentsReply:
        return await self.ask(
            agent_id, JobKind.QUERY_DEPLOYMENTS, {"environment_id": environment_id}, DeploymentsReply, timeout
        )

    async def logs(self, agent_id: str, environment_id: str, tail: int) -> LogsReply:
        return await self.ask(agent_id, JobKind.ENV_LOGS, {"environment_id": environment_id, "tail": tail}, LogsReply)

    async def odoo(self, agent_id: str, query: OdooQueryArgs) -> OdooReply:
        args = msgspec.to_builtins(query)
        return await self.ask(agent_id, JobKind.QUERY_ODOO, args, OdooReply, ODOO_QUERY_TIMEOUT_SECONDS)

    async def workspace(self, agent_id: str, kind: JobKind, args: WorkspaceArgs) -> WorkspaceReply:
        return await self.ask(agent_id, kind, msgspec.to_builtins(args), WorkspaceReply)

    async def set_domain(self, agent_id: str, environment_id: str, domain: str) -> DomainSetReply:
        return await self.ask(
            agent_id, JobKind.DOMAIN_SET, {"environment_id": environment_id, "domain": domain}, DomainSetReply
        )

    async def remove_domain(self, agent_id: str, environment_id: str) -> DomainRemoveReply:
        return await self.ask(agent_id, JobKind.DOMAIN_REMOVE, {"environment_id": environment_id}, DomainRemoveReply)

    async def verify_domain(self, agent_id: str, environment_id: str) -> DomainVerifyReply:
        return await self.ask(agent_id, JobKind.DOMAIN_VERIFY, {"environment_id": environment_id}, DomainVerifyReply)
