"""`reason` is kept for the grants made while a reason was still asked for."""

from __future__ import annotations

from enum import StrEnum
import uuid

from tortoise import fields
from tortoise.models import Model


class GrantState(StrEnum):
    BACKING_UP = "backing_up"
    ACTIVE = "active"
    FAILED = "failed"
    ENDED = "ended"


class ConsoleChangeGrantModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    session_id = fields.UUIDField(db_index=True)
    reason = fields.CharField(max_length=300)
    backup_job_id = fields.UUIDField()
    state = fields.CharField(max_length=16, default=str(GrantState.BACKING_UP))
    until = fields.DatetimeField(null=True)
    ready_at = fields.DatetimeField(null=True)
    created_by = fields.UUIDField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "console_change_grants"
