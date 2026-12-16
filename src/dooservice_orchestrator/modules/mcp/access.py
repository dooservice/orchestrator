"""What an agent may reach on each call: its grant, then the person's own access.

A grant can only narrow what its person may do. Every call reads the grant again, so a
revoked connection, an organization that turned agents off, or a person who lost their
role stops at the next call, not when a token expires. Agents never change production.
"""

from __future__ import annotations

from typing import Any
import uuid

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from mcp.server.auth.middleware.auth_context import get_access_token

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.access.errors import ProjectNotFoundError
from dooservice_orchestrator.modules.audit.domain import (
    Actor,
    AuditAction,
    AuditScope,
    AuditValue,
    Subject,
    SubjectKind,
)
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.api import EnvironmentOwnership
from dooservice_orchestrator.modules.identity.ports import AttemptLimits
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import EnvironmentMode

from .constants import CALL_WINDOW_SECONDS, CALLS_PER_WINDOW, MAX_JOBS_AT_ONCE
from .domain import Grant, GrantLevel
from .errors import (
    McpGrantNotFoundError,
    McpLevelRequiredError,
    McpOrgClosedError,
    McpProductionClosedError,
    McpTooManyJobsError,
)
from .repository import GrantRepository, JobRecord, OrgPolicyRepository


class ToolAccess:
    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.ports = Ports.of(app)
        self.jobs = JobRecord()
        self.grants = GrantRepository()
        self.policies = OrgPolicyRepository()

    @property
    def panel_url(self) -> str:
        return self.ports.get(Config).server.frontend_url.rstrip("/")

    @property
    def transport(self) -> JobTransport:
        return self.ports.get(JobTransport)

    async def grant(self) -> Grant:
        """The live grant of the token this call came with, counted against its limit."""
        token = get_access_token()
        grant = await self.grants.get(uuid.UUID(token.subject)) if token and token.subject else None
        if grant is None or not grant.live:
            raise McpGrantNotFoundError()
        if not await self.policies.enabled(grant.org_id):
            raise McpOrgClosedError()
        await self.ports.get(AttemptLimits).admit(f"mcp:grant:{grant.id}", CALLS_PER_WINDOW, CALL_WINDOW_SECONDS)
        await self.grants.used(grant.id)
        return grant

    async def project(
        self,
        grant: Grant,
        project_id: uuid.UUID,
        permission: Permission,
        level: GrantLevel = GrantLevel.READ,
        unlocked: bool = False,
    ) -> ProjectAccess:
        """A project the grant names, of its organization, that its person may act on as asked,
        through the same checks as the panel's guard: a locked project, a held one."""
        if not grant.reaches(level):
            raise McpLevelRequiredError()
        if not grant.covers(project_id):
            raise ProjectNotFoundError(str(project_id))
        access = await ProjectGuard.resolve(self.app, project_id, grant.user_id, permission, unlocked)
        if access.mapping.org_id != grant.org_id:
            raise ProjectNotFoundError(str(project_id))
        return access

    async def environment(self, access: ProjectAccess, environment_id: str) -> EnvironmentMode:
        """One of the project's environments, and its mode."""
        return await EnvironmentOwnership.locate(access, environment_id, self.transport)

    async def workable(self, access: ProjectAccess, environment_id: str) -> None:
        """One of the project's environments that is not production."""
        if await self.environment(access, environment_id) is EnvironmentMode.PRODUCTION:
            raise McpProductionClosedError()

    async def admit_job(self, grant: Grant) -> None:
        if await self.jobs.running(grant.org_id) >= MAX_JOBS_AT_ONCE:
            raise McpTooManyJobsError(MAX_JOBS_AT_ONCE)

    async def record(
        self,
        grant: Grant,
        access: ProjectAccess,
        tool: str,
        environment_id: str = "",
        data: dict[str, AuditValue] | None = None,
    ) -> None:
        """What an agent read or changed is on the record, as the person it acts for and through which agent."""
        subject = (
            Subject(SubjectKind.ENVIRONMENT, environment_id)
            if environment_id
            else Subject(SubjectKind.PROJECT, str(access.project_id))
        )
        details: dict[str, Any] = {
            "tool": tool,
            "client": grant.client_name,
            "project_name": access.mapping.project_name,
        }
        if environment_id:
            details["environment_name"] = await UsageRepository().environment_name(environment_id)
        await self.ports.get(AuditTrail).record(
            Actor.user(grant.user_id),
            AuditAction.MCP_TOOL_CALLED,
            subject,
            AuditScope(grant.org_id, access.project_id),
            details | (data or {}),
        )
