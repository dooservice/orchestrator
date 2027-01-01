from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
import uuid

from dooservice_orchestrator.modules.jobs.api import JobRepository

from .constants import (
    JOB_RECORD_SECONDS,
    ODOO_AUTHORIZATION_PENDING_SECONDS,
    ODOO_AUTHORIZATION_SECONDS,
    PROPOSAL_SECONDS,
    WORKSPACE_SECONDS,
)
from .domain import Grant, GrantLevel, Proposal, ProposalAction, ProposalState
from .models import (
    McpClientModel,
    McpGrantModel,
    McpJobModel,
    McpOrgPolicyModel,
    McpProposalModel,
    McpRequestModel,
    McpSecretModel,
    McpWorkspaceModel,
    OdooAuthorizationModel,
)
from .secrets import SecretKind, Secrets


class ClientRepository:
    async def get(self, client_id: str) -> dict[str, Any] | None:
        row = await McpClientModel.get_or_none(client_id=client_id)
        return row.information if row else None

    async def name_of(self, client_id: str) -> str:
        row = await McpClientModel.get_or_none(client_id=client_id)
        return row.name if row else client_id

    async def add(self, client_id: str, name: str, information: dict[str, Any]) -> None:
        await McpClientModel.create(client_id=client_id, name=name, information=information)

    async def replace(self, client_id: str, information: dict[str, Any]) -> None:
        await McpClientModel.filter(client_id=client_id).update(information=information)


class RequestRepository:
    """Authorizations waiting on the consent page, found by the id the panel's link carries."""

    async def open(self, client_id: str, parameters: dict[str, Any], seconds: int) -> str:
        request_id = Secrets.new()
        await McpRequestModel.create(
            id_hash=Secrets.hash(request_id),
            client_id=client_id,
            parameters=parameters,
            expires_at=datetime.now(UTC) + timedelta(seconds=seconds),
        )
        return request_id

    async def find(self, request_id: str) -> McpRequestModel | None:
        row = await McpRequestModel.get_or_none(id_hash=Secrets.hash(request_id))
        if row is None or row.expires_at <= datetime.now(UTC):
            return None
        return row

    async def close(self, request_id: str) -> None:
        await McpRequestModel.filter(id_hash=Secrets.hash(request_id)).delete()

    async def prune(self) -> int:
        return await McpRequestModel.filter(expires_at__lte=datetime.now(UTC)).delete()


class GrantRepository:
    async def create(
        self, client_id: str, user_id: uuid.UUID, org_id: uuid.UUID, project_ids: list[uuid.UUID], level: GrantLevel
    ) -> uuid.UUID:
        row = await McpGrantModel.create(
            client_id=client_id,
            user_id=user_id,
            org_id=org_id,
            project_ids=[str(project_id) for project_id in project_ids],
            level=str(level),
        )
        return row.id

    async def get(self, grant_id: uuid.UUID) -> Grant | None:
        row = await McpGrantModel.get_or_none(id=grant_id)
        return await self.domain(row) if row else None

    async def of_user(self, user_id: uuid.UUID) -> list[Grant]:
        rows = await McpGrantModel.filter(user_id=user_id, revoked_at=None).order_by("-created_at")
        return [await self.domain(row) for row in rows]

    async def of_org(self, org_id: uuid.UUID) -> list[Grant]:
        rows = await McpGrantModel.filter(org_id=org_id, revoked_at=None).order_by("-created_at")
        return [await self.domain(row) for row in rows]

    async def used(self, grant_id: uuid.UUID) -> None:
        await McpGrantModel.filter(id=grant_id).update(last_used_at=datetime.now(UTC))

    async def revoke(self, grant_id: uuid.UUID) -> None:
        await McpGrantModel.filter(id=grant_id, revoked_at=None).update(revoked_at=datetime.now(UTC))
        await McpSecretModel.filter(grant_id=grant_id).delete()

    async def supersede(self, grant: uuid.UUID, user_id: uuid.UUID, org_id: uuid.UUID, client_name: str) -> int:
        """Connecting an agent again replaces its earlier connection: an agent registers anew each
        time it signs in, so it is known by the name it gives, of the same person and organization."""
        replaced = 0
        for row in await McpGrantModel.filter(user_id=user_id, org_id=org_id, revoked_at=None).exclude(id=grant):
            if await ClientRepository().name_of(row.client_id) == client_name:
                await self.revoke(row.id)
                replaced += 1
        return replaced

    @staticmethod
    async def domain(row: McpGrantModel) -> Grant:
        return Grant(
            id=row.id,
            client_id=row.client_id,
            client_name=await ClientRepository().name_of(row.client_id),
            user_id=row.user_id,
            org_id=row.org_id,
            project_ids=tuple(uuid.UUID(project_id) for project_id in row.project_ids),
            level=GrantLevel(row.level),
            created_at=row.created_at,
            last_used_at=row.last_used_at,
            revoked_at=row.revoked_at,
        )


class SecretRepository:
    """Codes and tokens of grants: a secret is found by its hash and lives until it expires."""

    async def issue(
        self,
        kind: SecretKind,
        grant_id: uuid.UUID,
        seconds: int,
        prefix: str = "",
        details: dict[str, Any] | None = None,
    ) -> tuple[str, datetime]:
        secret = Secrets.new(prefix)
        expires_at = datetime.now(UTC) + timedelta(seconds=seconds)
        await McpSecretModel.create(
            hash=Secrets.hash(secret), kind=str(kind), grant_id=grant_id, expires_at=expires_at, details=details or {}
        )
        return secret, expires_at

    async def find(self, kind: SecretKind, secret: str) -> McpSecretModel | None:
        row = await McpSecretModel.get_or_none(hash=Secrets.hash(secret), kind=str(kind))
        if row is None or row.expires_at <= datetime.now(UTC):
            return None
        return row

    async def spend(self, secret: str) -> None:
        await McpSecretModel.filter(hash=Secrets.hash(secret)).delete()

    async def end(self, grant_id: uuid.UUID, kind: SecretKind) -> None:
        """Every secret of one kind a grant holds: its access tokens, once a refresh replaces them."""
        await McpSecretModel.filter(grant_id=grant_id, kind=str(kind)).delete()

    async def prune(self) -> int:
        return await McpSecretModel.filter(expires_at__lte=datetime.now(UTC)).delete()


class OrgPolicyRepository:
    async def enabled(self, org_id: uuid.UUID) -> bool:
        row = await McpOrgPolicyModel.get_or_none(org_id=org_id)
        return row is None or row.enabled

    async def set(self, org_id: uuid.UUID, enabled: bool) -> None:
        await McpOrgPolicyModel.update_or_create(defaults={"enabled": enabled}, org_id=org_id)


class JobRecord:
    """The jobs agents sent: how many of an organization's still run, and which environments a
    grant's clones created."""

    async def add(self, job_id: uuid.UUID, grant: Grant, kind: str, environment_id: str = "") -> None:
        await McpJobModel.create(
            job_id=job_id, grant_id=grant.id, org_id=grant.org_id, kind=kind, environment_id=environment_id
        )

    async def running(self, org_id: uuid.UUID) -> int:
        since = datetime.now(UTC) - timedelta(seconds=JOB_RECORD_SECONDS)
        sent = await McpJobModel.filter(org_id=org_id, created_at__gte=since).values_list("job_id", flat=True)
        return await JobRepository().unfinished([uuid.UUID(str(job_id)) for job_id in sent])

    async def cloned(self, grant_id: uuid.UUID, kind: str, environment_id: str) -> bool:
        return await McpJobModel.exists(grant_id=grant_id, kind=kind, environment_id=environment_id)

    async def prune(self) -> int:
        return await McpJobModel.filter(
            created_at__lte=datetime.now(UTC) - timedelta(seconds=JOB_RECORD_SECONDS)
        ).delete()


class ProposalRepository:
    """Actions on production agents asked for. Deciding one is a single conditional update, so
    two people deciding at once cannot both win, and one past its time reads as expired."""

    async def open(
        self,
        grant: Grant,
        project_id: uuid.UUID,
        environment_id: str,
        action: ProposalAction,
        reason: str,
        backup_id: str = "",
        revision: int | None = None,
        workers: int | None = None,
    ) -> Proposal:
        row = await McpProposalModel.create(
            grant_id=grant.id,
            client_name=grant.client_name,
            requested_by=grant.user_id,
            org_id=grant.org_id,
            project_id=project_id,
            environment_id=environment_id,
            action=str(action),
            reason=reason,
            backup_id=backup_id,
            revision=revision,
            workers=workers,
            state=str(ProposalState.PENDING),
            expires_at=datetime.now(UTC) + timedelta(seconds=PROPOSAL_SECONDS),
        )
        return self.domain(row)

    async def get(self, proposal_id: uuid.UUID) -> Proposal | None:
        row = await McpProposalModel.get_or_none(id=proposal_id)
        return self.domain(row) if row else None

    async def pending_in(self, project_ids: list[uuid.UUID]) -> list[Proposal]:
        if not project_ids:
            return []
        rows = await McpProposalModel.filter(
            project_id__in=project_ids, state=str(ProposalState.PENDING), expires_at__gt=datetime.now(UTC)
        ).order_by("created_at")
        return [self.domain(row) for row in rows]

    async def decide(self, proposal_id: uuid.UUID, state: ProposalState, user_id: uuid.UUID) -> bool:
        """True for the one call that moved it out of pending while it was still in time."""
        moved = await McpProposalModel.filter(
            id=proposal_id, state=str(ProposalState.PENDING), expires_at__gt=datetime.now(UTC)
        ).update(state=str(state), decided_by=user_id, decided_at=datetime.now(UTC))
        return moved == 1

    async def started(self, proposal_id: uuid.UUID, job_id: uuid.UUID) -> None:
        await McpProposalModel.filter(id=proposal_id).update(job_id=job_id)

    async def expire(self) -> int:
        return await McpProposalModel.filter(
            state=str(ProposalState.PENDING), expires_at__lte=datetime.now(UTC)
        ).update(state=str(ProposalState.EXPIRED))

    @staticmethod
    def domain(row: McpProposalModel) -> Proposal:
        state = ProposalState(row.state)
        if state is ProposalState.PENDING and row.expires_at <= datetime.now(UTC):
            state = ProposalState.EXPIRED
        return Proposal(
            id=row.id,
            grant_id=row.grant_id,
            client_name=row.client_name,
            requested_by=row.requested_by,
            org_id=row.org_id,
            project_id=row.project_id,
            environment_id=row.environment_id,
            action=ProposalAction(row.action),
            reason=row.reason,
            backup_id=row.backup_id,
            revision=row.revision,
            state=state,
            created_at=row.created_at,
            expires_at=row.expires_at,
            decided_by=row.decided_by,
            decided_at=row.decided_at,
            job_id=row.job_id,
            workers=row.workers,
        )


class WorkspaceRecord:
    """The workspaces agents opened: each is its connection's alone."""

    async def open(
        self, workspace_id: uuid.UUID, grant: Grant, project_id: uuid.UUID, environment_id: str, branch: str
    ) -> None:
        await McpWorkspaceModel.create(
            id=workspace_id, grant_id=grant.id, project_id=project_id, environment_id=environment_id, branch=branch
        )

    async def of(self, workspace_id: uuid.UUID, grant: Grant) -> McpWorkspaceModel | None:
        return await McpWorkspaceModel.get_or_none(id=workspace_id, grant_id=grant.id, closed_at=None)

    async def close(self, workspace_id: uuid.UUID) -> None:
        await McpWorkspaceModel.filter(id=workspace_id).update(closed_at=datetime.now(UTC))

    async def stale(self) -> list[McpWorkspaceModel]:
        since = datetime.now(UTC) - timedelta(seconds=WORKSPACE_SECONDS)
        return await McpWorkspaceModel.filter(closed_at=None, created_at__lte=since)


class OdooAuthorizations:
    """Who each person is in each environment's Odoo. A pending row waits for Odoo to say which
    user accepted its request; an expired one, pending or not, is as good as gone."""

    async def current(self, user_id: uuid.UUID, environment_id: str) -> OdooAuthorizationModel | None:
        return await self.live(user_id, environment_id).filter(odoo_uid__isnull=False).first()

    async def pending(self, user_id: uuid.UUID, environment_id: str) -> OdooAuthorizationModel | None:
        return await self.live(user_id, environment_id).filter(odoo_uid__isnull=True).first()

    async def open(
        self, user_id: uuid.UUID, project_id: uuid.UUID, environment_id: str, client_name: str
    ) -> OdooAuthorizationModel:
        return await OdooAuthorizationModel.create(
            request=uuid.uuid4().hex,
            user_id=user_id,
            project_id=project_id,
            environment_id=environment_id,
            client_name=client_name,
            expires_at=datetime.now(UTC) + timedelta(seconds=ODOO_AUTHORIZATION_PENDING_SECONDS),
        )

    async def waiting(self, request: str) -> OdooAuthorizationModel | None:
        return await OdooAuthorizationModel.get_or_none(
            request=request, odoo_uid__isnull=True, expires_at__gt=datetime.now(UTC)
        )

    async def confirm(self, row: OdooAuthorizationModel, uid: int, login: str, name: str) -> OdooAuthorizationModel:
        row.odoo_uid, row.odoo_login, row.odoo_name = uid, login, name
        row.expires_at = datetime.now(UTC) + timedelta(seconds=ODOO_AUTHORIZATION_SECONDS)
        await row.save()
        return row

    async def of_user(self, user_id: uuid.UUID) -> list[OdooAuthorizationModel]:
        return await OdooAuthorizationModel.filter(
            user_id=user_id, odoo_uid__isnull=False, expires_at__gt=datetime.now(UTC)
        ).order_by("-created_at")

    async def remove(self, user_id: uuid.UUID, authorization_id: uuid.UUID) -> bool:
        return bool(await OdooAuthorizationModel.filter(id=authorization_id, user_id=user_id).delete())

    async def forget(self, row: OdooAuthorizationModel) -> None:
        await row.delete()

    async def forget_environments(self, environment_ids: frozenset[str]) -> None:
        await OdooAuthorizationModel.filter(environment_id__in=list(environment_ids)).delete()

    async def prune(self) -> None:
        await OdooAuthorizationModel.filter(expires_at__lte=datetime.now(UTC)).delete()

    @staticmethod
    def live(user_id: uuid.UUID, environment_id: str):
        return OdooAuthorizationModel.filter(
            user_id=user_id, environment_id=environment_id, expires_at__gt=datetime.now(UTC)
        ).order_by("-created_at")
