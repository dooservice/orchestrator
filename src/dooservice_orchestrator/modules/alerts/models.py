"""Append-only alert events: an `opened` row and later a separate `resolved` one; neither is rewritten.

Deduplication needs no mutation: a sweep skips a problem whose newest event for that
subject and kind is already `opened`.
"""

from __future__ import annotations

from tortoise import fields
from tortoise.models import Model

from .domain import AlertEvent, AlertState


class AlertModel(Model):
    id = fields.CharField(max_length=96, primary_key=True)
    state = fields.CharField(max_length=16, default=str(AlertState.OPENED))
    scope = fields.CharField(max_length=16, default="server")
    subject_id = fields.UUIDField(db_index=True)
    agent_id = fields.UUIDField(db_index=True)
    project_id = fields.UUIDField(null=True, db_index=True)
    environment_id = fields.UUIDField(null=True)
    org_id = fields.UUIDField(null=True, db_index=True)
    kind = fields.CharField(max_length=32)
    subject = fields.CharField(max_length=255, default="")
    detail = fields.CharField(max_length=512, default="")

    occurred_at = fields.DatetimeField(db_index=True)
    notified_at = fields.DatetimeField(null=True)
    notified_count = fields.IntField(default=0)

    class Meta(Model.Meta):
        table = "alerts"

    def to_event(self) -> AlertEvent:
        return AlertEvent(
            subject_id=self.subject_id,
            kind=self.kind,
            state=self.state,
            occurred_at=self.occurred_at,
            detail=self.detail,
        )


class AlertDeliveryModel(Model):
    id = fields.UUIDField(primary_key=True)
    alert_id = fields.CharField(max_length=96, db_index=True)
    address = fields.CharField(max_length=320)
    delivered = fields.BooleanField(default=True)
    sent_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "alert_deliveries"
