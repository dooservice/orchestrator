"""An environment's Odoo data, read as the person's own Odoo user, through the server's agent.

The person authorizes their Odoo user once per environment, signed in to that Odoo; until then
every tool answers with the link to do it. Odoo then applies that user's groups and record
rules, never returns secrets, and rolls back every read. Reading asks the console's permission:
`environment:console` in development, and in production `environment:console:production` and
the organization's leave for AI there. Calling a method changes data, so it needs a connection
that works, and it is never offered on production.
"""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.connect.api import ConnectKeys, OdooSigning
from dooservice_orchestrator.modules.console.api import ConsolePolicies
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.notifications.api import EmailTemplates
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import AgentCapability, EnvironmentMode, OdooOperation, OdooQueryArgs, OdooReply

from ..access import ToolAccess
from ..constants import DEFAULT_ODOO_ROWS, MAX_ODOO_ROWS, ODOO_NOT_AUTHORIZED
from ..domain import Grant, GrantLevel
from ..errors import (
    McpOdooAddressMissingError,
    McpOdooAuthorizationNeededError,
    McpOdooRefusedError,
    McpOdooUnavailableError,
    McpProductionDataClosedError,
)
from ..models import OdooAuthorizationModel
from ..repository import OdooAuthorizations
from .hints import READS, WORKS

#: The words of Odoo's authorization page, from the person's language.
AUTHORIZE_TEXTS = ("title", "body", "allow", "cancel", "done", "refused")


class OdooTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access
        self.authorizations = OdooAuthorizations()

    def register(self, server: MCPServer) -> None:
        add = server.add_tool
        add(
            self.odoo_models,
            name="odoo_models",
            title="List Odoo models",
            description="List the models installed in an environment's Odoo, filtered by name or technical name.",
            annotations=READS,
        )
        add(
            self.odoo_fields,
            name="odoo_fields",
            title="Describe an Odoo model",
            description="Describe a model's fields: type, label, relation, whether required, stored or read only.",
            annotations=READS,
        )
        add(
            self.odoo_search_read,
            name="odoo_search_read",
            title="Read Odoo records",
            description=(
                f"Count the records of a model a domain matches and read a page of them, at most {MAX_ODOO_ROWS}, "
                'with the fields asked for. domain is an Odoo domain, e.g. [["state", "=", "posted"]]. Nothing '
                "read is ever changed."
            ),
            annotations=READS,
        )
        add(
            self.odoo_call,
            name="odoo_call",
            title="Call an Odoo method",
            description=(
                "Call a public method of a model, or of the records ids names, in a development or staging "
                "environment, and keep what it changed: create, write, action_confirm… Never on production."
            ),
            annotations=WORKS,
        )

    async def odoo_models(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, search: str = "", limit: int = DEFAULT_ODOO_ROWS
    ) -> dict[str, Any]:
        grant, access, target = await self.reading(project_id, environment_id)
        values = {"search": search, "limit": self.rows(limit), "offset": 0}
        return await self.ask(grant, access, "odoo_models", target, OdooOperation.MODELS, values)

    async def odoo_fields(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, model: str, fields: list[str] | None = None
    ) -> dict[str, Any]:
        grant, access, target = await self.reading(project_id, environment_id)
        values = {"model": model, "fields": fields or []}
        return await self.ask(grant, access, "odoo_fields", target, OdooOperation.FIELDS, values)

    async def odoo_search_read(
        self,
        project_id: uuid.UUID,
        environment_id: uuid.UUID,
        model: str,
        domain: list[Any] | None = None,
        fields: list[str] | None = None,
        limit: int = DEFAULT_ODOO_ROWS,
        offset: int = 0,
        order: str = "",
    ) -> dict[str, Any]:
        grant, access, target = await self.reading(project_id, environment_id)
        values = {
            "model": model,
            "domain": domain or [],
            "fields": fields or [],
            "limit": self.rows(limit),
            "offset": max(0, offset),
            "order": order,
        }
        return await self.ask(grant, access, "odoo_search_read", target, OdooOperation.SEARCH_READ, values)

    async def odoo_call(
        self,
        project_id: uuid.UUID,
        environment_id: uuid.UUID,
        model: str,
        method: str,
        ids: list[int] | None = None,
        args: list[Any] | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE, GrantLevel.WORK)
        target = str(environment_id)
        await self.access.workable(access, target)
        self.reachable(access)
        values = {
            "model": model,
            "method": method,
            "ids": ids or [],
            "args": args or [],
            "kwargs": kwargs or {},
            "commit": True,
        }
        return await self.ask(grant, access, "odoo_call", target, OdooOperation.CALL, values)

    async def reading(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> tuple[Grant, ProjectAccess, str]:
        """The console's permission for the environment, the production one on production."""
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE)
        target = str(environment_id)
        if await self.access.environment(access, target) is EnvironmentMode.PRODUCTION:
            access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE_PRODUCTION)
            if not (await ConsolePolicies().of(grant.org_id)).production_ai:
                raise McpProductionDataClosedError()
        self.reachable(access)
        return grant, access, target

    @staticmethod
    def reachable(access: ProjectAccess) -> None:
        if not access.agent.can(AgentCapability.ODOO_AS_USER):
            raise McpOdooUnavailableError()

    async def ask(
        self,
        grant: Grant,
        access: ProjectAccess,
        tool: str,
        environment_id: str,
        operation: OdooOperation,
        values: dict[str, Any],
    ) -> dict[str, Any]:
        """Run as the person's Odoo user and put on the record what was read, or why not."""
        authorization = await self.authorized(grant, access, environment_id)
        reply = await self.send(access, environment_id, operation, values | {"uid": authorization.odoo_uid})
        await self.access.record(
            grant,
            access,
            tool,
            environment_id,
            {
                "model": values.get("model") or None,
                "method": values.get("method") or None,
                "odoo_user": authorization.odoo_login,
                "records": reply.answer.get("count") if reply.ok else None,
                "refused": reply.code or None,
            },
        )
        if reply.code == ODOO_NOT_AUTHORIZED:
            await self.authorizations.forget(authorization)
            raise McpOdooAuthorizationNeededError(await self.link(grant, access, environment_id))
        if not reply.ok:
            raise McpOdooRefusedError(reply.code, reply.error)
        return reply.answer

    async def authorized(self, grant: Grant, access: ProjectAccess, environment_id: str) -> OdooAuthorizationModel:
        """The person's Odoo user here, once Odoo says they accepted; the link to do it until then."""
        current = await self.authorizations.current(grant.user_id, environment_id)
        if current is not None:
            return current
        pending = await self.authorizations.pending(grant.user_id, environment_id)
        if pending is not None:
            reply = await self.send(access, environment_id, OdooOperation.AUTHORIZATION, {"request": pending.request})
            if reply.ok:
                answer = reply.answer
                return await self.authorizations.confirm(
                    pending, int(answer["uid"]), str(answer.get("login", "")), str(answer.get("name", ""))
                )
        raise McpOdooAuthorizationNeededError(await self.link(grant, access, environment_id))

    async def link(self, grant: Grant, access: ProjectAccess, environment_id: str) -> str:
        published = await PublishedHostnameRepository.find(HostnameOwner.ENVIRONMENT, environment_id)
        if published is None or published.project_id != access.project_id:
            raise McpOdooAddressMissingError()
        pending = await self.authorizations.pending(grant.user_id, environment_id)
        if pending is None:
            pending = await self.authorizations.open(grant.user_id, access.project_id, environment_id)
        user = await UserRepository().get(grant.user_id)
        templates = self.access.ports.get(EmailTemplates)
        kept = {"client": grant.client_name, "user": "{user}", "database": "{database}"}
        texts = {key: templates.text(user.language, f"mcp.authorize.{key}", **kept) for key in AUTHORIZE_TEXTS}
        return self.signing.authorize_link(published.fqdn, environment_id, user.email, pending.request, texts)

    async def send(
        self, access: ProjectAccess, environment_id: str, operation: OdooOperation, values: dict[str, Any]
    ) -> OdooReply:
        token = self.signing.operation(environment_id, str(operation), values)
        return await AgentQueries(self.access.transport).odoo(access.agent_id, OdooQueryArgs(environment_id, token))

    @property
    def signing(self) -> OdooSigning:
        return OdooSigning(self.access.ports.get(ConnectKeys))

    @staticmethod
    def rows(limit: int) -> int:
        return max(1, min(limit, MAX_ODOO_ROWS))
