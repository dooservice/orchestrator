from __future__ import annotations

from datetime import UTC, datetime
import logging
import secrets
import uuid

from dooservice_orchestrator.modules.orgs.api import OrganizationRepository

from .domain import AlertLevel
from .errors import AlertRecipientNotFoundError
from .mails import AudienceMails
from .models import AlertMemberLevelModel, AlertRecipientModel
from .recipients import OrgAudience

log = logging.getLogger(__name__)


class AlertAudienceService:
    def __init__(self, orgs: OrganizationRepository, mailer, mails: AudienceMails) -> None:
        self.orgs = orgs
        self.audience = OrgAudience(orgs)
        self.mailer = mailer
        self.mails = mails

    async def members(self, org_id: uuid.UUID) -> list[tuple[uuid.UUID, str, str, str, AlertLevel]]:
        levels = {row.user_id: AlertLevel(row.level) for row in await AlertMemberLevelModel.filter(org_id=org_id)}
        return [
            (user_id, name, email, role, levels.get(user_id, AlertLevel.ALL))
            for user_id, name, email, _, role in await self.orgs.operator_people(org_id)
        ]

    async def added(self, org_id: uuid.UUID) -> list[AlertRecipientModel]:
        return await AlertRecipientModel.filter(org_id=org_id).order_by("email")

    async def set_member_level(self, org_id: uuid.UUID, user_id: uuid.UUID, level: AlertLevel) -> None:
        await AlertMemberLevelModel.update_or_create(
            org_id=org_id, user_id=user_id, defaults={"level": str(level), "id": uuid.uuid4()}
        )

    async def add(
        self, org_id: uuid.UUID, org: str, email: str, level: AlertLevel, language: str
    ) -> AlertRecipientModel:
        """The address hears nothing until it confirms by link; adding it again resends the link."""
        row = await AlertRecipientModel.get_or_none(org_id=org_id, email=email)
        if row is None:
            row = await AlertRecipientModel.create(
                id=uuid.uuid4(),
                org_id=org_id,
                email=email,
                level=str(level),
                language=language,
                token=secrets.token_urlsafe(32),
            )
        if row.confirmed_at is None:
            subject, html = self.mails.invitation(org, row.token, row.language)
            await self.mailer.send(row.email, subject, html)
        return row

    async def change(self, org_id: uuid.UUID, recipient_id: uuid.UUID, level: AlertLevel) -> None:
        if not await AlertRecipientModel.filter(org_id=org_id, id=recipient_id).update(level=str(level)):
            raise AlertRecipientNotFoundError("that address is not among this organization's recipients")

    async def remove(self, org_id: uuid.UUID, recipient_id: uuid.UUID) -> None:
        if not await AlertRecipientModel.filter(org_id=org_id, id=recipient_id).delete():
            raise AlertRecipientNotFoundError("that address is not among this organization's recipients")

    async def confirm(self, token: str) -> None:
        if not token or not await AlertRecipientModel.filter(token=token).update(confirmed_at=datetime.now(UTC)):
            raise AlertRecipientNotFoundError("that link is not valid any more")

    async def leave(self, token: str) -> None:
        """Idempotent: leaving twice is not an error."""
        if token:
            await AlertRecipientModel.filter(token=token).delete()

    async def test(self, org_id: uuid.UUID, org: str) -> int:
        sent = 0
        for person in await self.audience.recipients(org_id, None):
            subject, html = self.mails.test(org, person.language)
            try:
                await self.mailer.send(person.address, subject, html)
                sent += 1
            except Exception:
                log.exception("could not send the alerts test to an address of %s", org_id)
        return sent
