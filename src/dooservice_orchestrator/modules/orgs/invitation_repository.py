from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import secrets
import uuid

from .constants import INVITATION_TOKEN_BYTES
from .domain import Invitation, InvitationStatus, OrgId, OrgRole, ProjectScope
from .errors import InvitationNotFoundError
from .invitation_models import OrgInvitationModel


class InvitationToken:
    """The link's secret: handed out once in the email, kept only as its hash."""

    @staticmethod
    def issue() -> tuple[str, str]:
        token = secrets.token_urlsafe(INVITATION_TOKEN_BYTES)
        return token, InvitationToken.hash_of(token)

    @staticmethod
    def hash_of(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class InvitationRepository:
    async def create(
        self,
        org_id: OrgId,
        email: str,
        role: OrgRole,
        scope: ProjectScope,
        project_ids: list[uuid.UUID],
        production_console: bool,
        invited_by: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> Invitation:
        model = await OrgInvitationModel.create(
            org_id=org_id,
            email=email,
            role=str(role),
            scope=str(scope),
            project_ids=[str(project_id) for project_id in project_ids],
            production_console=production_console,
            invited_by=invited_by,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        return model.to_struct()

    async def list_pending(self, org_id: OrgId) -> list[Invitation]:
        """Expired ones included: the inviter resends or revokes them."""
        models = await OrgInvitationModel.filter(org_id=org_id, status=str(InvitationStatus.PENDING)).order_by(
            "-created_at"
        )
        return [model.to_struct() for model in models]

    async def get(self, org_id: OrgId, invitation_id: uuid.UUID) -> Invitation:
        model = await OrgInvitationModel.get_or_none(id=invitation_id, org_id=org_id)
        if model is None:
            raise InvitationNotFoundError()
        return model.to_struct()

    async def find_by_token(self, token: str) -> Invitation | None:
        model = await OrgInvitationModel.get_or_none(token_hash=InvitationToken.hash_of(token))
        return model.to_struct() if model else None

    async def renew(self, invitation_id: uuid.UUID, token_hash: str, expires_at: datetime) -> Invitation:
        await OrgInvitationModel.filter(id=invitation_id).update(token_hash=token_hash, expires_at=expires_at)
        return (await OrgInvitationModel.get(id=invitation_id)).to_struct()

    async def finish(
        self, invitation_id: uuid.UUID, status: InvitationStatus, accepted_by: uuid.UUID | None = None
    ) -> bool:
        """Only from pending, in one statement: of two acceptances racing, one wins."""
        updated = await OrgInvitationModel.filter(id=invitation_id, status=str(InvitationStatus.PENDING)).update(
            status=str(status), accepted_by=accepted_by, finished_at=datetime.now(UTC)
        )
        return updated == 1

    async def revoke_pending_to(self, org_id: OrgId, email: str) -> None:
        await OrgInvitationModel.filter(org_id=org_id, email=email, status=str(InvitationStatus.PENDING)).update(
            status=str(InvitationStatus.REVOKED), finished_at=datetime.now(UTC)
        )

    async def forget_org(self, org_id: OrgId) -> None:
        await OrgInvitationModel.filter(org_id=org_id).delete()
