from __future__ import annotations

from datetime import datetime
import uuid

from dooservice_kernel.http import Schema

from .domain import Grant, GrantLevel, Proposal, ProposalAction, ProposalState


class ConsentProject(Schema):
    """`can_work`: the person may change the project, so an agent may work there for them."""

    id: uuid.UUID
    name: str
    odoo_version: str
    can_work: bool = False
    can_propose: bool = False


class ConsentOrg(Schema):
    id: uuid.UUID
    name: str
    enabled: bool
    projects: list[ConsentProject]


class ConsentRequestResponse(Schema):
    client_name: str
    redirect_host: str
    scopes: list[str]
    orgs: list[ConsentOrg]


class ConsentApproval(Schema):
    org_id: uuid.UUID
    project_ids: list[uuid.UUID]
    level: GrantLevel = GrantLevel.READ


class ConsentAnswer(Schema):
    redirect_url: str


class GrantResponse(Schema):
    id: uuid.UUID
    client_name: str
    user_id: uuid.UUID
    org_id: uuid.UUID
    project_ids: list[uuid.UUID]
    level: str
    created_at: datetime
    last_used_at: datetime | None

    @classmethod
    def of(cls, grant: Grant) -> GrantResponse:
        return cls(
            id=grant.id,
            client_name=grant.client_name,
            user_id=grant.user_id,
            org_id=grant.org_id,
            project_ids=list(grant.project_ids),
            level=str(grant.level),
            created_at=grant.created_at,
            last_used_at=grant.last_used_at,
        )


class OrgMcpResponse(Schema):
    enabled: bool
    grants: list[GrantResponse]


class OrgMcpUpdate(Schema):
    enabled: bool


class ProposalResponse(Schema):
    """`can_decide`: the person is an admin of its project, so they approve or reject it."""

    id: uuid.UUID
    client_name: str
    requested_by: str
    project_id: uuid.UUID
    project_name: str
    environment_id: str
    environment_name: str
    action: ProposalAction
    reason: str
    backup_id: str
    revision: int | None
    workers: int | None
    state: ProposalState
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    job_id: uuid.UUID | None
    can_decide: bool

    @classmethod
    def of(
        cls, proposal: Proposal, requested_by: str, project_name: str, environment_name: str, can_decide: bool
    ) -> ProposalResponse:
        return cls(
            id=proposal.id,
            client_name=proposal.client_name,
            requested_by=requested_by,
            project_id=proposal.project_id,
            project_name=project_name,
            environment_id=proposal.environment_id,
            environment_name=environment_name,
            action=proposal.action,
            reason=proposal.reason,
            backup_id=proposal.backup_id,
            revision=proposal.revision,
            workers=proposal.workers,
            state=proposal.state,
            created_at=proposal.created_at,
            expires_at=proposal.expires_at,
            decided_at=proposal.decided_at,
            job_id=proposal.job_id,
            can_decide=can_decide and proposal.state is ProposalState.PENDING,
        )


class OdooAuthorizationResponse(Schema):
    """An environment where the person's AI reads Odoo as their Odoo user, until `expires_at`."""

    id: uuid.UUID
    project_id: uuid.UUID
    environment_id: str
    environment_name: str
    odoo_name: str
    odoo_login: str
    expires_at: datetime
