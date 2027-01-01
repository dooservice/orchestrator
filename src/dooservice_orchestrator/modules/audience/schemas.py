from __future__ import annotations

import uuid

from pydantic import Field
from spica.fields.validated import EmailAddress
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import LanguageCode

from .domain import AlertLevel
from .models import AlertRecipientModel


class AlertMemberResponse(Schema):
    user_id: str
    name: str
    email: str
    role: str
    level: AlertLevel
    me: bool

    @classmethod
    def of(cls, member: tuple[uuid.UUID, str, str, str, AlertLevel], viewer: uuid.UUID) -> AlertMemberResponse:
        user_id, name, email, role, level = member
        return cls(user_id=str(user_id), name=name, email=email, role=role, level=level, me=user_id == viewer)


class AlertRecipientResponse(Schema):
    id: str
    email: str
    level: AlertLevel
    confirmed: bool

    @classmethod
    def of(cls, row: AlertRecipientModel) -> AlertRecipientResponse:
        return cls(id=str(row.id), email=row.email, level=AlertLevel(row.level), confirmed=row.confirmed_at is not None)


class AlertAudienceResponse(Schema):
    members: list[AlertMemberResponse]
    added: list[AlertRecipientResponse]


class AlertLevelRequest(Schema):
    level: AlertLevel


class AddAlertRecipientRequest(Schema):
    email: EmailAddress
    level: AlertLevel = AlertLevel.ALL
    language: LanguageCode = "es"


class AlertTokenRequest(Schema):
    token: str = Field(min_length=1, max_length=64)


class AlertTestResponse(Schema):
    sent: int
