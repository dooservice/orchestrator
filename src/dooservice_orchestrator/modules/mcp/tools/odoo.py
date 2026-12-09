"""An environment's Odoo data, through the ORM, as its admin user, by the server's agent.

Reading asks the console's permission: `environment:console` in development, and in
production `environment:console:production` and the organization's leave for AI there.
Every read is rolled back on the server. Calling a method changes data, so it needs a
connection that works, and it is never offered on production.
"""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.api import AgentQueries
from dooservice_orchestrator.modules.console.api import ConsolePolicies
from dooservice_orchestrator.modules.environments.api import EnvironmentOwnership
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol import AgentCapability, EnvironmentMode, OdooOperation, OdooQueryArgs

from ..access import ToolAccess
from ..constants import DEFAULT_ODOO_ROWS, MAX_ODOO_ROWS
from ..domain import Grant, GrantLevel
from ..errors import McpOdooUnavailableError, McpProductionDataClosedError
from .hints import READS, WORKS


class OdooTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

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
        query = OdooQueryArgs(
            environment_id=target, operation=OdooOperation.MODELS, search=search, limit=self.rows(limit)
        )
        return await self.ask(grant, access, "odoo_models", query)

    async def odoo_fields(
        self, project_id: uuid.UUID, environment_id: uuid.UUID, model: str, fields: list[str] | None = None
    ) -> dict[str, Any]:
        grant, access, target = await self.reading(project_id, environment_id)
        query = OdooQueryArgs(environment_id=target, operation=OdooOperation.FIELDS, model=model, fields=fields or [])
        return await self.ask(grant, access, "odoo_fields", query)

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
        query = OdooQueryArgs(
            environment_id=target,
            operation=OdooOperation.SEARCH_READ,
            model=model,
            domain=domain or [],
            fields=fields or [],
            limit=self.rows(limit),
            offset=max(0, offset),
            order=order,
        )
        return await self.ask(grant, access, "odoo_search_read", query)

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
        await self.reachable(access)
        query = OdooQueryArgs(
            environment_id=target,
            operation=OdooOperation.CALL,
            model=model,
            method=method,
            ids=ids or [],
            args=args or [],
            kwargs=kwargs or {},
            commit=True,
        )
        return await self.ask(grant, access, "odoo_call", query)

    async def reading(self, project_id: uuid.UUID, environment_id: uuid.UUID) -> tuple[Grant, ProjectAccess, str]:
        """The console's permission for the environment, the production one on production."""
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE)
        target = str(environment_id)
        await self.access.environment(access, target)
        if await EnvironmentOwnership.mode_of(access, target, self.access.transport) is EnvironmentMode.PRODUCTION:
            access = await self.access.project(grant, project_id, Permission.ENVIRONMENT_CONSOLE_PRODUCTION)
            if not (await ConsolePolicies().of(grant.org_id)).production_ai:
                raise McpProductionDataClosedError()
        await self.reachable(access)
        return grant, access, target

    @staticmethod
    async def reachable(access: ProjectAccess) -> None:
        if not (await AgentRepository().get(access.agent_pk)).can(AgentCapability.ODOO_QUERY):
            raise McpOdooUnavailableError()

    async def ask(self, grant: Grant, access: ProjectAccess, tool: str, query: OdooQueryArgs) -> dict[str, Any]:
        await self.access.record(
            grant, access, tool, query.environment_id, {"model": query.model or None, "method": query.method or None}
        )
        reply = await AgentQueries(self.access.transport).odoo(access.agent_id, query)
        return reply.answer

    @staticmethod
    def rows(limit: int) -> int:
        return max(1, min(limit, MAX_ODOO_ROWS))
