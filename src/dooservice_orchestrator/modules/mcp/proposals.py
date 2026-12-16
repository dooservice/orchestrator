"""Actions on production an agent proposes and a person decides on the panel.

An agent never changes production. It asks, with its reason; the organization's owners and
admins are written to, and an admin of the project approves or rejects it. Approving runs
the very action the panel's own button runs.
"""

from __future__ import annotations

import uuid

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI

from dooservice_orchestrator.modules.access.api import AccessService
from dooservice_orchestrator.modules.access.domain import Permission, ProjectRole
from dooservice_orchestrator.modules.access.ports import OrgStandingPort
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrail
from dooservice_orchestrator.modules.environments.api import EnvironmentActions
from dooservice_orchestrator.modules.environments.errors import ProductionNeedsAdminError
from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer
from dooservice_orchestrator.modules.orgs.api import OrganizationRepository
from dooservice_orchestrator.modules.projects.api import ProjectGuard, ProjectRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import ProjectResources, UsageRepository, WorkerChangeTime
from dooservice_orchestrator.modules.resources.ports import WorkerPort

from .constants import PROPOSAL_PATH
from .domain import Grant, Proposal, ProposalAction, ProposalState
from .errors import McpProposalClosedError, McpProposalIncompleteError, McpProposalNotFoundError
from .repository import ProposalRepository


class Proposals:
    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.ports = Ports.of(app)
        self.repository = ProposalRepository()

    async def propose(
        self,
        grant: Grant,
        access: ProjectAccess,
        environment_id: str,
        action: ProposalAction,
        reason: str,
        backup_id: str = "",
        revision: int | None = None,
        workers: int | None = None,
    ) -> Proposal:
        if action is ProposalAction.RESTORE and not backup_id:
            raise McpProposalIncompleteError("backup_id")
        if action is ProposalAction.ROLLBACK and revision is None:
            raise McpProposalIncompleteError("revision")
        if action is ProposalAction.RESIZE and workers is None:
            raise McpProposalIncompleteError("workers")
        proposal = await self.repository.open(
            grant, access.project_id, environment_id, action, reason, backup_id, revision, workers
        )
        await self.record(Actor.user(grant.user_id), AuditAction.MCP_PROPOSED, proposal)
        await ProposalMails(self.ports).send(proposal, access.mapping.project_name)
        return proposal

    async def readable(self, proposal_id: uuid.UUID, user_id: uuid.UUID) -> Proposal:
        """A proposal of a project the person may read; any other reads as missing."""
        proposal = await self.repository.get(proposal_id)
        readable = await self.access.list_permitted_project_ids(user_id, Permission.PROJECT_READ)
        if proposal is None or proposal.project_id not in readable:
            raise McpProposalNotFoundError()
        return proposal

    async def decidable(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """The projects where the person is an admin, the only ones whose proposals they decide."""
        return set(await self.access.list_permitted_project_ids(user_id, Permission.BACKUP_RESTORE))

    async def waiting(self, user_id: uuid.UUID) -> list[Proposal]:
        return await self.repository.pending_in(list(await self.decidable(user_id)))

    async def approve(self, proposal_id: uuid.UUID, user_id: uuid.UUID) -> Proposal:
        proposal = await self.readable(proposal_id, user_id)
        access = await self.decider(proposal, user_id)
        if not await self.repository.decide(proposal.id, ProposalState.APPROVED, user_id):
            raise McpProposalClosedError()
        job_id = await self.run(proposal, access, user_id)
        if job_id is not None:
            await self.repository.started(proposal.id, job_id)
        await self.record(Actor.user(user_id), AuditAction.MCP_PROPOSAL_APPROVED, proposal)
        return await self.readable(proposal.id, user_id)

    async def run(self, proposal: Proposal, access: ProjectAccess, user_id: uuid.UUID) -> uuid.UUID | None:
        """The job it started; a resize has none, since it waits for the maintenance window."""
        actions = EnvironmentActions.of(self.app)
        target = proposal.environment_id
        if proposal.action is ProposalAction.RESTORE:
            return await actions.restore(access, target, proposal.backup_id)
        if proposal.action is ProposalAction.ROLLBACK:
            return await actions.rollback(access, target, proposal.revision or 0)
        if proposal.action is ProposalAction.RESIZE:
            resources = ProjectResources(self.ports.get(WorkerPort))
            await resources.set_workers(
                proposal.project_id, proposal.workers or 1, user_id, WorkerChangeTime.MAINTENANCE
            )
            return None
        return await actions.rebuild(access, target)

    async def reject(self, proposal_id: uuid.UUID, user_id: uuid.UUID) -> Proposal:
        proposal = await self.readable(proposal_id, user_id)
        await self.decider(proposal, user_id)
        if not await self.repository.decide(proposal.id, ProposalState.REJECTED, user_id):
            raise McpProposalClosedError()
        await self.record(Actor.user(user_id), AuditAction.MCP_PROPOSAL_REJECTED, proposal)
        return await self.readable(proposal.id, user_id)

    async def decider(self, proposal: Proposal, user_id: uuid.UUID) -> ProjectAccess:
        """An admin of the project, with the action's own permission, on a project not locked."""
        if proposal.state is not ProposalState.PENDING:
            raise McpProposalClosedError()
        access = await ProjectGuard.resolve(
            self.app, proposal.project_id, user_id, proposal.action.permission, unlocked=True
        )
        if access.membership.role is not ProjectRole.ADMIN:
            raise ProductionNeedsAdminError()
        return access

    @property
    def access(self) -> AccessService:
        return AccessService(self.ports.get(OrgStandingPort))

    async def record(self, actor: Actor, action: AuditAction, proposal: Proposal) -> None:
        await self.ports.get(AuditTrail).record(
            actor,
            action,
            Subject(SubjectKind.ENVIRONMENT, proposal.environment_id),
            AuditScope(proposal.org_id, proposal.project_id),
            {"client": proposal.client_name, "action": str(proposal.action), "proposal": str(proposal.id)},
        )


class ProposalMails:
    """The email that tells an organization's owners and admins a proposal waits for them,
    each in their own language."""

    def __init__(self, ports: Ports) -> None:
        self.mailer = ports.get(Mailer)
        self.templates = ports.get(EmailTemplates)
        self.panel_url = ports.get(Config).server.frontend_url.rstrip("/")

    async def send(self, proposal: Proposal, project_name: str) -> None:
        environment = await UsageRepository().environment_name(proposal.environment_id) or project_name
        url = self.panel_url + PROPOSAL_PATH.format(proposal_id=proposal.id)
        for email, language in await OrganizationRepository().operators(proposal.org_id):
            subject, html = self.compose(proposal, project_name, environment, url, language)
            await self.mailer.send(email, subject, html)

    def compose(self, proposal: Proposal, project: str, environment: str, url: str, language: str) -> tuple[str, str]:
        action = self.templates.text(language, f"mcp.proposal.actions.{proposal.action}", workers=proposal.workers)
        values = {
            "client": proposal.client_name,
            "action": action,
            "project": project,
            "environment": environment,
            "reason": proposal.reason,
        }

        def text(key: str) -> str:
            return self.templates.text(language, f"mcp.proposal.{key}", **values)

        headline = text("subject")
        html = self.templates.render(
            "notice.html",
            language,
            label=self.templates.text(language, "tags.environment"),
            headline=headline,
            detail=text("detail"),
            action=text("action"),
            action_url=url,
            note=text("note"),
        )
        return self.templates.tagged(language, "environment", headline), html


class ProposalNames:
    """What the panel shows of a proposal besides its own fields: whose project, which
    environment, who asked."""

    @staticmethod
    async def of(proposal: Proposal) -> tuple[str, str]:
        project = await ProjectRepository().get(proposal.project_id)
        environment = await UsageRepository().environment_name(proposal.environment_id)
        return project.project_name, environment or project.project_name
