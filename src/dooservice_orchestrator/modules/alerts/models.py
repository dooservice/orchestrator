"""Alert events: an `opened` row and later a separate `resolved` one.

The opened row also takes the time it was resolved, so what is open now is read from the
rows without one rather than from the whole history.
"""

from __future__ import annotations

from tortoise import fields
from tortoise.indexes import Index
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
    resolved_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "alerts"
        indexes = (Index(fields=("state", "resolved_at")),)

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


class WeeklyReportModel(Model):
    """A week's report of an organization, written as it is mailed so a second replica or a restart
    never mails it twice."""

    id = fields.CharField(max_length=64, primary_key=True)
    org_id = fields.UUIDField(db_index=True)
    week = fields.DateField()
    delivered = fields.IntField(default=0)
    sent_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "weekly_reports"
