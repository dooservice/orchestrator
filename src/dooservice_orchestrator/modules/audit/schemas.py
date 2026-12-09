from __future__ import annotations

from datetime import datetime
import uuid

from dooservice_kernel.http import Schema

from .domain import ActorKind, AuditEntry, AuditValue, SubjectKind


class AuditEntryResponse(Schema):
    """`actor` is the email kept when it happened, or the server's id; `subject_name` is
    today's name of what it was done to, when there still is one."""

    sequence: int
    at: datetime
    actor_kind: str
    actor: str
    action: str
    project_id: uuid.UUID | None
    subject_kind: str
    subject_id: str
    subject_name: str
    data: dict[str, AuditValue]

    @classmethod
    def of(cls, entry: AuditEntry, names: dict[str, str]) -> AuditEntryResponse:
        return cls(
            sequence=entry.sequence,
            at=entry.created_at,
            actor_kind=entry.actor_kind,
            actor=entry.actor_email if entry.actor_kind == ActorKind.USER else entry.actor_id,
            action=entry.action,
            project_id=entry.project_id,
            subject_kind=entry.subject_kind,
            subject_id=entry.subject_id,
            subject_name=cls.name_of(entry, names),
            data=entry.data,
        )

    @staticmethod
    def name_of(entry: AuditEntry, names: dict[str, str]) -> str:
        if entry.subject_kind == SubjectKind.MEMBER:
            return names.get(entry.subject_id, "")
        project = entry.data.get("project_name")
        return project if isinstance(project, str) else ""


class AuditPageResponse(Schema):
    """`next_before` is the cursor for the next, older page; null once there is none."""

    entries: list[AuditEntryResponse]
    next_before: int | None
