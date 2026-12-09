"""Rows here are only ever inserted: nothing updates or deletes them, and no pruning reaches them."""

from __future__ import annotations

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import AuditAnchor, AuditEntry, StoredAnchor


class AuditEventModel(Model):
    id = fields.BigIntField(primary_key=True)
    sequence = fields.BigIntField(unique=True)
    created_at = fields.DatetimeField()
    actor_kind = fields.CharField(max_length=16)
    actor_id = fields.CharField(max_length=255, default="")
    actor_email = fields.CharField(max_length=254, default="")
    action = fields.CharField(max_length=48)
    org_id = fields.UUIDField(null=True)
    project_id = fields.UUIDField(null=True)
    subject_kind = fields.CharField(max_length=24)
    subject_id = fields.CharField(max_length=255, default="")
    data = fields.JSONField(default=dict)
    prev_hash = fields.CharField(max_length=64)
    hash = fields.CharField(max_length=64)

    class Meta(Model.Meta):
        table = "audit_events"
        indexes = (Index(fields=("org_id", "sequence")), Index(fields=("project_id", "sequence")))

    def to_struct(self) -> AuditEntry:
        return AuditEntry(
            sequence=self.sequence,
            created_at=self.created_at,
            actor_kind=self.actor_kind,
            actor_id=self.actor_id,
            actor_email=self.actor_email,
            action=self.action,
            org_id=self.org_id,
            project_id=self.project_id,
            subject_kind=self.subject_kind,
            subject_id=self.subject_id,
            data=dict(self.data),
            prev_hash=self.prev_hash,
            hash=self.hash,
        )


class AuditAnchorModel(Model):
    id = fields.BigIntField(primary_key=True)
    sequence = fields.BigIntField(unique=True)
    head_hash = fields.CharField(max_length=64)
    anchored_at = fields.DatetimeField()
    copies = fields.JSONField(default=list)

    class Meta(Model.Meta):
        table = "audit_anchors"

    def to_struct(self) -> StoredAnchor:
        return StoredAnchor(
            anchor=AuditAnchor(sequence=self.sequence, head_hash=self.head_hash, anchored_at=self.anchored_at),
            copies=list(self.copies),
        )
