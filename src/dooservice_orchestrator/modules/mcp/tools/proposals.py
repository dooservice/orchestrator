"""Proposing an action on production, which a person approves on the panel, and following it."""

from __future__ import annotations

from typing import Any
import uuid

from dooservice_kernel.validated import Description, OptionalIdentifier
from mcp.server.mcpserver import MCPServer

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.environments.api import EnvironmentOwnership
from dooservice_protocol import EnvironmentMode

from ..access import ToolAccess
from ..constants import PROPOSAL_PATH
from ..domain import GrantLevel, Proposal, ProposalAction
from ..errors import McpNotProductionError, McpProposalNotFoundError
from ..proposals import Proposals
from ..repository import ProposalRepository
from .hints import READS, WORKS

#: What an agent is told to do once it proposed.
WAIT = (
    "A person approves or rejects it on the panel within a day. Call get_proposal until it is decided; "
    "once approved, follow its job_id with follow_job."
)


class ProposalTools:
    def __init__(self, access: ToolAccess) -> None:
        self.access = access

    def register(self, server: MCPServer) -> None:
        server.add_tool(
            self.propose_production_action,
            name="propose_production_action",
            title="Propose an action on production",
            description=(
                "Ask a person to restore a backup (backup_id), go back to an earlier deployment (revision) or "
                "rebuild a production environment. Nothing happens until an admin of the project approves it on "
                f"the panel; give the reason they will read. {WAIT}"
            ),
            annotations=WORKS,
        )
        server.add_tool(
            self.get_proposal,
            name="get_proposal",
            title="Follow a proposal",
            description="Say whether a proposal on production is pending, approved, rejected or expired, and its job.",
            annotations=READS,
        )

    async def propose_production_action(
        self,
        project_id: uuid.UUID,
        environment_id: uuid.UUID,
        action: ProposalAction,
        reason: Description,
        backup_id: OptionalIdentifier = "",
        revision: int | None = None,
    ) -> dict[str, Any]:
        grant = await self.access.grant()
        access = await self.access.project(grant, project_id, action.permission, GrantLevel.PROPOSE)
        target = str(environment_id)
        await self.access.environment(access, target)
        if await EnvironmentOwnership.mode_of(access, target, self.access.transport) is not EnvironmentMode.PRODUCTION:
            raise McpNotProductionError()
        proposal = await Proposals(self.access.app).propose(grant, access, target, action, reason, backup_id, revision)
        await self.access.record(grant, access, "propose_production_action", target, {"action": str(action)})
        return self.answer(proposal) | {"next": WAIT}

    async def get_proposal(self, proposal_id: uuid.UUID) -> dict[str, Any]:
        grant = await self.access.grant()
        proposal = await ProposalRepository().get(proposal_id)
        if proposal is None or proposal.org_id != grant.org_id or not grant.covers(proposal.project_id):
            raise McpProposalNotFoundError()
        access = await self.access.project(grant, proposal.project_id, Permission.PROJECT_READ)
        await self.access.record(grant, access, "get_proposal", proposal.environment_id)
        return self.answer(proposal)

    def answer(self, proposal: Proposal) -> dict[str, Any]:
        return {
            "proposal_id": str(proposal.id),
            "action": str(proposal.action),
            "state": str(proposal.state),
            "environment_id": proposal.environment_id,
            "expires_at": proposal.expires_at.isoformat(),
            "decided_at": proposal.decided_at.isoformat() if proposal.decided_at else None,
            "job_id": str(proposal.job_id) if proposal.job_id else None,
            "approve_on": self.access.panel_url + PROPOSAL_PATH.format(proposal_id=proposal.id),
        }
